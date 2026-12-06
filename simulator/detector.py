import cv2
import json
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from ultralytics import YOLO

from simulator.config import SimulatorConfig
from simulator.models import RadarFrame, RadarTarget
from simulator.projection import GroundProjector
from simulator.resources import resolve_resource_path


class RadarDetector:
    """
    Runs YOLO multi-object tracking on video frames and converts visual detections
    into simulated RadarFrame target streams with temporal class smoothing and
    physical-size sanity filtering.
    """

    def __init__(self, config: Optional[SimulatorConfig] = None):
        self.config = config or SimulatorConfig()

        # Determine model path (supports frozen PyInstaller bundles)
        model_path = resolve_resource_path(self.config.model_path)
        if not model_path.exists():
            for fallback in ("models/yolo11s.pt", "models/yolo11n.pt", "models/yolov8n.pt"):
                alt_path = resolve_resource_path(fallback)
                if alt_path.exists():
                    model_path = alt_path
                    break

        self.model = YOLO(str(model_path))
        self.projector: Optional[GroundProjector] = None

        # Per-track confidence-weighted class voting: track_id -> {cls_id: score}
        self._class_votes: Dict[int, Dict[int, float]] = defaultdict(lambda: defaultdict(float))
        self._final_track_classes: Dict[int, int] = {}

    def initialize_projector(self, frame_width: int, frame_height: int):
        self.projector = GroundProjector(
            frame_width=frame_width,
            frame_height=frame_height,
            min_distance_m=self.config.road_min_dist_m,
            max_distance_m=self.config.road_max_dist_m,
            road_width_m=self.config.road_width_m,
            lane_count=self.config.lane_count,
        )

    def _score_and_vote_class(
        self,
        track_id: int,
        cls_id: int,
        conf: float,
        bbox: List[int],
        frame_w: int,
        frame_h: int,
    ) -> int:
        """
        Accumulates confidence-weighted, edge-aware, and size-sanitized votes
        for track_id and returns the current winning class_id.
        """
        x1, y1, x2, y2 = bbox
        is_clipped = (
            x1 <= 4
            or y1 <= 4
            or x2 >= (frame_w - 4)
            or y2 >= (frame_h - 4)
        )
        edge_factor = 0.2 if is_clipped else 1.0
        weight = (conf ** 2) * edge_factor

        # Physical-size sanity weighting for full (unclipped) boxes
        if not is_clipped and self.projector is not None:
            est_w_m, est_h_m = self.projector.estimate_box_size_m(x1, y1, x2, y2)
            # Large vehicles should not be voted as motorcycles, and tiny two-wheelers not as buses/trucks
            if cls_id == 3 and est_w_m > 2.6 and est_h_m > 2.6:  # motorcycle
                weight *= 0.15
            elif cls_id == 2 and est_w_m > 4.0 and est_h_m > 4.5:  # car on full-size truck/bus
                weight *= 0.35
            elif cls_id in (5, 7) and est_w_m < 1.6 and est_h_m < 2.4:  # bus/truck on tiny two-wheeler
                weight *= 0.20

        votes = self._class_votes[track_id]
        votes[cls_id] += max(0.001, weight)
        best_cls_id = max(votes, key=votes.get)
        self._final_track_classes[track_id] = best_cls_id
        return best_cls_id

    def _track_frame(self, frame: cv2.typing.MatLike, device: str):
        return self.model.track(
            source=frame,
            persist=True,
            classes=self.config.vehicle_classes,
            conf=self.config.conf_threshold,
            iou=self.config.iou_threshold,
            imgsz=self.config.imgsz,
            agnostic_nms=True,
            tracker=self.config.tracker,
            verbose=False,
            device=device,
        )

    def process_frame(
        self,
        frame: cv2.typing.MatLike,
        frame_id: int,
        timestamp: float,
    ) -> RadarFrame:
        """Processes a single BGR video frame and returns a RadarFrame."""
        frame_h, frame_w = frame.shape[:2]
        if self.projector is None:
            self.initialize_projector(frame_w, frame_h)

        # Run tracking (ByteTrack) on traffic vehicle classes (auto-fallback to CPU if CUDA/cuDNN fails)
        try:
            results = self._track_frame(frame, self.config.device)
        except Exception as exc:
            if str(self.config.device).startswith("cuda"):
                print(f"[Detector] CUDA tracking failed ({exc!r}); falling back to CPU.")
                self.config.device = "cpu"
                results = self._track_frame(frame, "cpu")
            else:
                raise

        radar_targets: List[RadarTarget] = []
        active_track_ids: List[int] = []

        if results and len(results) > 0 and results[0].boxes is not None:
            boxes = results[0].boxes
            for i in range(len(boxes)):
                track_id = int(boxes.id[i]) if boxes.id is not None else (i + 1000)
                raw_cls_id = int(boxes.cls[i])
                conf = float(boxes.conf[i])
                xyxy = boxes.xyxy[i].cpu().numpy().astype(int).tolist()

                stable_cls_id = self._score_and_vote_class(
                    track_id=track_id,
                    cls_id=raw_cls_id,
                    conf=conf,
                    bbox=xyxy,
                    frame_w=frame_w,
                    frame_h=frame_h,
                )
                cls_name = self.model.names.get(stable_cls_id, "vehicle")

                x1, y1, x2, y2 = xyxy
                foot_u = (x1 + x2) / 2.0
                foot_v = float(y2)
                is_clipped_v = (y1 <= 6) or (y2 >= frame_h - 6)

                x_m, y_m, speed_kmh, azimuth_deg, lane = self.projector.update_track(
                    track_id=track_id,
                    timestamp=timestamp,
                    u=foot_u,
                    v=foot_v,
                    is_clipped_v=is_clipped_v,
                )

                radar_targets.append(
                    RadarTarget(
                        id=track_id,
                        x=x_m,
                        y=y_m,
                        speed_kmh=speed_kmh,
                        lane=lane,
                        target_class=cls_name,
                        class_id=stable_cls_id,
                        azimuth_deg=azimuth_deg,
                        confidence=conf,
                        bbox=[x1, y1, x2, y2],
                    )
                )
                active_track_ids.append(track_id)

        self.projector.prune_old_tracks(active_track_ids)
        return RadarFrame(frame_id=frame_id, timestamp=timestamp, targets=radar_targets)

    def analyze_video(
        self,
        video_path: str,
        output_json_path: str,
        max_frames: Optional[int] = None,
        progress_callback=None,
        stop_event=None,
    ) -> Optional[Dict]:
        """
        Processes an entire video offline, applies track-wide majority class voting
        across all frames (eliminating mid-track class flickering), and saves to JSON.
        """
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            raise FileNotFoundError(f"Cannot open video: {video_path}")

        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if max_frames and max_frames > 0:
            total_frames = min(total_frames, max_frames)
        fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        duration = total_frames / fps if fps > 0 else 0.0

        self.initialize_projector(width, height)
        self._class_votes.clear()
        self._final_track_classes.clear()

        frames_data = []
        first_measured_speed: Dict[int, float] = {}
        unmeasured_targets: Dict[int, List[Dict]] = defaultdict(list)
        frame_idx = 0

        while cap.isOpened():
            if stop_event is not None and stop_event.is_set():
                cap.release()
                return None
            if max_frames and frame_idx >= max_frames:
                break
            ret, frame = cap.read()
            if not ret:
                break

            timestamp = frame_idx / fps
            radar_frame = self.process_frame(frame, frame_idx, timestamp)
            frame_dict = radar_frame.to_dict()
            for tgt_dict in frame_dict["targets"]:
                tid = tgt_dict["id"]
                if self.projector.has_measured_speed(tid):
                    if tid not in first_measured_speed:
                        first_measured_speed[tid] = tgt_dict["speed_kmh"]
                else:
                    unmeasured_targets[tid].append(tgt_dict)
            frames_data.append(frame_dict)

            frame_idx += 1
            if progress_callback:
                progress_callback(frame_idx, total_frames, len(radar_frame.targets))

        cap.release()

        # Retroactive pass: assign each track's final winning class and backfill initial speeds
        for tid, tgt_dicts in unmeasured_targets.items():
            if tid in first_measured_speed:
                for td in tgt_dicts:
                    td["speed_kmh"] = first_measured_speed[tid]

        for frame_dict in frames_data:
            for tgt in frame_dict.get("targets", []):
                tid = tgt.get("id")
                if tid in self._final_track_classes:
                    best_cls_id = self._final_track_classes[tid]
                    tgt["class_id"] = best_cls_id
                    tgt["target_class"] = self.model.names.get(best_cls_id, tgt["target_class"])

        metadata = {
            "source_video": video_path,
            "total_frames": len(frames_data),
            "fps": fps,
            "width": width,
            "height": height,
            "duration_seconds": len(frames_data) / fps if fps > 0 else duration,
            "frames": frames_data,
        }

        out_path = Path(output_json_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(metadata, f, indent=2)

        return metadata
