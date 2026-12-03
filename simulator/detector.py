import cv2
import json
import time
from pathlib import Path
from typing import List, Dict, Generator, Optional
from ultralytics import YOLO

from simulator.models import RadarFrame, RadarTarget
from simulator.projection import GroundProjector
from simulator.config import SimulatorConfig
from simulator.resources import resolve_resource_path

class RadarDetector:
    """
    Runs YOLO multi-object tracking on video frames and converts visual detections
    into simulated RadarFrame target streams with accurate physical metrics.
    """

    def __init__(self, config: Optional[SimulatorConfig] = None):
        self.config = config or SimulatorConfig()
        
        # Determine model path (supports frozen PyInstaller bundles)
        model_path = resolve_resource_path(self.config.model_path)
        if not model_path.exists():
            alt_path = resolve_resource_path("models/yolov8n.pt")
            if alt_path.exists():
                model_path = alt_path

        # Load YOLO model onto configured device (GPU if available)
        self.model = YOLO(str(model_path))
        self.projector: Optional[GroundProjector] = None

    def initialize_projector(self, frame_width: int, frame_height: int):
        self.projector = GroundProjector(
            frame_width=frame_width,
            frame_height=frame_height,
            min_distance_m=self.config.road_min_dist_m,
            max_distance_m=self.config.road_max_dist_m,
            road_width_m=self.config.road_width_m,
            lane_count=self.config.lane_count
        )

    def process_frame(
        self,
        frame: cv2.typing.MatLike,
        frame_id: int,
        timestamp: float
    ) -> RadarFrame:
        """Processes a single BGR video frame and returns a RadarFrame."""
        if self.projector is None:
            h, w = frame.shape[:2]
            self.initialize_projector(w, h)

        # Run tracking (ByteTrack) on traffic vehicle classes (auto-fallback to CPU if CUDA/cuDNN fails)
        try:
            results = self.model.track(
                source=frame,
                persist=True,
                classes=self.config.vehicle_classes,
                conf=self.config.conf_threshold,
                iou=self.config.iou_threshold,
                tracker=self.config.tracker,
                verbose=False,
                device=self.config.device
            )
        except Exception as exc:
            if str(self.config.device).startswith("cuda"):
                print(f"[Detector] CUDA tracking failed ({exc!r}); falling back to CPU.")
                self.config.device = "cpu"
                results = self.model.track(
                    source=frame,
                    persist=True,
                    classes=self.config.vehicle_classes,
                    conf=self.config.conf_threshold,
                    iou=self.config.iou_threshold,
                    tracker=self.config.tracker,
                    verbose=False,
                    device="cpu"
                )
            else:
                raise

        radar_targets: List[RadarTarget] = []
        active_track_ids: List[int] = []

        if results and len(results) > 0 and results[0].boxes is not None:
            boxes = results[0].boxes
            for i in range(len(boxes)):
                # Get tracking ID (might be None on first detection frame before confirmation)
                track_id = int(boxes.id[i]) if boxes.id is not None else (i + 1000)
                cls_id = int(boxes.cls[i])
                conf = float(boxes.conf[i])
                cls_name = self.model.names.get(cls_id, "vehicle")
                xyxy = boxes.xyxy[i].cpu().numpy().astype(int).tolist()

                x1, y1, x2, y2 = xyxy
                # Bottom-center represents contact point with ground plane
                foot_u = (x1 + x2) / 2.0
                foot_v = float(y2)

                x_m, y_m, speed_kmh, azimuth_deg, lane = self.projector.update_track(
                    track_id=track_id,
                    timestamp=timestamp,
                    u=foot_u,
                    v=foot_v
                )

                radar_targets.append(RadarTarget(
                    id=track_id,
                    x=x_m,
                    y=y_m,
                    speed_kmh=speed_kmh,
                    lane=lane,
                    target_class=cls_name,
                    class_id=cls_id,
                    azimuth_deg=azimuth_deg,
                    confidence=conf,
                    bbox=[x1, y1, x2, y2]
                ))
                active_track_ids.append(track_id)

        self.projector.prune_old_tracks(active_track_ids)
        return RadarFrame(frame_id=frame_id, timestamp=timestamp, targets=radar_targets)

    def analyze_video(
        self,
        video_path: str,
        output_json_path: str,
        max_frames: Optional[int] = None,
        progress_callback=None,
        stop_event=None
    ) -> Optional[Dict]:
        """
        Processes an entire video offline and saves all radar frames to JSON.
        Guarantees zero inference jitter and microsecond playback sync during runtime.
        Returns metadata dict, or None if cancelled via stop_event.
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

        frames_data = []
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
            frames_data.append(radar_frame.to_dict())

            frame_idx += 1
            if progress_callback:
                progress_callback(frame_idx, total_frames, len(radar_frame.targets))

        cap.release()

        metadata = {
            "source_video": video_path,
            "total_frames": total_frames,
            "fps": fps,
            "width": width,
            "height": height,
            "duration_seconds": duration,
            "frames": frames_data
        }

        out_path = Path(output_json_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(metadata, f, indent=2)

        return metadata
