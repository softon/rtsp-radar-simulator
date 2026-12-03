"""Background QThread workers for non-blocking YOLO analysis, RTSP/UDP simulation, and live preview."""

import json
import threading
import time
import traceback
from typing import Dict, List, Optional

import cv2
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

from simulator.config import SimulatorConfig
from simulator.detector import RadarDetector
from simulator.gui.widgets import render_annotated_frame
from simulator.models import RadarFrame
from simulator.protocols import get_protocol
from simulator.rtsp_streamer import RTSPStreamer
from simulator.tcp_server import TCPRadarServer
from simulator.udp_emitter import UDPRadarEmitter


class AnalyzeWorker(QThread):
    """Runs offline YOLO + ByteTrack analysis without freezing the UI."""

    progress = Signal(int, int, int)       # current, total, active_targets
    completed = Signal(dict)               # metadata dict
    cancelled = Signal()
    error = Signal(str)

    def __init__(
        self,
        video_path: str,
        output_path: str,
        config: SimulatorConfig,
        max_frames: Optional[int] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.video_path = video_path
        self.output_path = output_path
        self.config = config
        self.max_frames = max_frames
        self._stop_event = threading.Event()

    def request_cancel(self):
        self._stop_event.set()

    def run(self):
        try:
            detector = RadarDetector(self.config)

            def on_progress(current: int, total: int, target_count: int):
                self.progress.emit(current, total, target_count)

            metadata = detector.analyze_video(
                video_path=self.video_path,
                output_json_path=self.output_path,
                max_frames=self.max_frames,
                progress_callback=on_progress,
                stop_event=self._stop_event,
            )
            if metadata is None or self._stop_event.is_set():
                self.cancelled.emit()
            else:
                self.completed.emit(metadata)
        except Exception as exc:
            msg = str(exc).strip() or repr(exc)
            tb = traceback.format_exc()
            self.error.emit(f"{msg}\n\n{tb}")


class PreviewWorker(QThread):
    """
    Renders annotated video frames for the GUI preview panel.
    Supports 'local' (zero-latency file sync) and 'rtsp' (end-to-end RTSP client verification).
    """

    frame_ready = Signal(QImage)
    status_message = Signal(str)

    def __init__(
        self,
        video_path: str,
        rtsp_url: str,
        mode: str = "local",
        draw_boxes: bool = True,
        parent=None,
    ):
        super().__init__(parent)
        self.video_path = video_path
        self.rtsp_url = rtsp_url
        self.mode = mode
        self.draw_boxes = draw_boxes
        self._running = True
        self._lock = threading.Lock()
        self._latest_frame_id = 0
        self._latest_targets: list = []

    def update_state(self, frame_id: int, targets: list):
        with self._lock:
            self._latest_frame_id = frame_id
            self._latest_targets = list(targets)

    def set_draw_boxes(self, enabled: bool):
        with self._lock:
            self.draw_boxes = enabled

    def stop(self):
        self._running = False

    def run(self):
        if self.mode == "rtsp":
            self._run_rtsp_preview()
        else:
            self._run_local_preview()

    def _run_local_preview(self):
        cap = cv2.VideoCapture(self.video_path)
        if not cap.isOpened():
            self.status_message.emit(f"Preview error: cannot open {self.video_path}")
            return

        fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
        frame_interval = 1.0 / max(1.0, fps)
        cap_idx = 0
        last_render_t = 0.0
        last_rendered_idx = -1

        try:
            while self._running:
                with self._lock:
                    target_idx = self._latest_frame_id
                    targets = list(self._latest_targets)
                    draw_boxes = self.draw_boxes

                if target_idx == last_rendered_idx:
                    time.sleep(0.015)
                    continue

                # Only seek back to start when the video genuinely looped
                if cap_idx > 10 and target_idx < cap_idx - 5:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    cap_idx = 0

                # If target is still slightly behind (e.g. startup pre-read frame 0), wait
                if target_idx < cap_idx:
                    time.sleep(0.015)
                    continue

                # Fast-forward with grab() (no image decode) until target_idx, then retrieve()
                grabbed = False
                while cap_idx <= target_idx and self._running:
                    if not cap.grab():
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        cap_idx = 0
                        grabbed = False
                        break
                    grabbed = True
                    cap_idx += 1

                now = time.perf_counter()
                if grabbed and (now - last_render_t) >= 0.04:
                    ret, frame = cap.retrieve()
                    if ret and frame is not None:
                        qimg = render_annotated_frame(frame, targets, draw_boxes=draw_boxes, target_width=1024)
                        self.frame_ready.emit(qimg)
                        last_render_t = now
                        last_rendered_idx = target_idx
                else:
                    time.sleep(min(0.015, frame_interval * 0.4))
        finally:
            cap.release()

    def _run_rtsp_preview(self):
        self.status_message.emit(f"Connecting preview to {self.rtsp_url}...")
        cap = None
        deadline = time.time() + 8.0
        while self._running and time.time() < deadline:
            c = cv2.VideoCapture(self.rtsp_url)
            if c.isOpened():
                cap = c
                break
            c.release()
            time.sleep(0.4)

        if cap is None:
            if self._running:
                self.status_message.emit(f"Could not connect to RTSP stream: {self.rtsp_url}")
            return

        self.status_message.emit(f"Preview connected to {self.rtsp_url}")
        try:
            while self._running and cap.isOpened():
                ret, frame = cap.read()
                if not ret:
                    time.sleep(0.01)
                    continue
                with self._lock:
                    targets = list(self._latest_targets)
                    draw_boxes = self.draw_boxes
                qimg = render_annotated_frame(frame, targets, draw_boxes=draw_boxes, target_width=1024)
                self.frame_ready.emit(qimg)
        finally:
            if cap is not None:
                cap.release()


class SimulationWorker(QThread):
    """Manages MediaMTX + FFmpeg RTSP streaming and synchronized UDP radar emissions."""

    started_ok = Signal(str)               # rtsp_url
    telemetry = Signal(dict)               # frame_id, packets, loop_count, targets, sample_payload
    finished_clean = Signal()
    error = Signal(str)

    def __init__(
        self,
        video_path: str,
        tracks_path: str,
        rtsp_port: int,
        rtsp_path: str,
        radar_host: str,
        radar_port: int,
        protocol_name: str,
        loop: bool,
        transcode: bool,
        rate_scale: float = 1.0,
        lane_count: int = 3,
        include_point_cloud: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.video_path = video_path
        self.tracks_path = tracks_path
        self.rtsp_port = rtsp_port
        self.rtsp_path = rtsp_path
        self.radar_host = radar_host
        self.radar_port = radar_port
        self.protocol_name = protocol_name
        self.loop = loop
        self.transcode = transcode
        self.rate_scale = rate_scale
        self.lane_count = lane_count
        self.include_point_cloud = include_point_cloud

        self._rtsp_streamer: Optional[RTSPStreamer] = None
        self._emitter = None
        self._preview_worker: Optional[PreviewWorker] = None
        self._stop_requested = False

    def attach_preview_worker(self, preview_worker: Optional[PreviewWorker]):
        self._preview_worker = preview_worker

    def request_stop(self):
        self._stop_requested = True
        if self._emitter is not None:
            self._emitter.stop()
        if self._rtsp_streamer is not None:
            self._rtsp_streamer.stop()

    def run(self):
        try:
            self._rtsp_streamer = RTSPStreamer(
                rtsp_port=self.rtsp_port,
                rtsp_path=self.rtsp_path,
            )
            is_tcp = self.protocol_name == "tcm873"
            if is_tcp:
                proto = get_protocol(
                    self.protocol_name,
                    lane_count=self.lane_count,
                    include_point_cloud=self.include_point_cloud,
                )
                self._emitter = TCPRadarServer(
                    host=self.radar_host,
                    port=self.radar_port,
                    protocol=proto,
                )
            else:
                proto = get_protocol(self.protocol_name)
                self._emitter = UDPRadarEmitter(
                    host=self.radar_host,
                    port=self.radar_port,
                    protocol=proto,
                )

            rtsp_url = self._rtsp_streamer.start_streaming(
                self.video_path,
                loop=self.loop,
                transcode_h264=self.transcode,
            )
            if self._stop_requested:
                return

            self.started_ok.emit(rtsp_url)
            last_ui_emit = 0.0

            def on_frame_sent(frame: RadarFrame, loop_idx: int):
                nonlocal last_ui_emit
                if self._preview_worker is not None:
                    self._preview_worker.update_state(frame.frame_id, frame.targets)

                now = time.perf_counter()
                if (now - last_ui_emit) >= 0.08:  # ~12.5 Hz UI telemetry refresh
                    last_ui_emit = now
                    sample_hex = ""
                    try:
                        encoded = proto.encode(frame)
                        if self.protocol_name == "tcm863_json":
                            sample_hex = encoded.decode("utf-8", errors="replace")
                        else:
                            sample_hex = f"[{len(encoded)}B] {encoded[:36].hex(' ')}..."
                    except Exception:
                        pass

                    self.telemetry.emit({
                        "frame_id": frame.frame_id,
                        "timestamp": frame.timestamp,
                        "packets": self._emitter.total_packets_sent if self._emitter else 0,
                        "clients": self._emitter.client_count if self._emitter else 0,
                        "loop_count": loop_idx,
                        "targets": frame.targets,
                        "sample_payload": sample_hex,
                    })

            self._emitter.replay_tracks(
                self.tracks_path,
                loop=self.loop,
                rate_scale=self.rate_scale,
                on_frame_sent=on_frame_sent,
            )
            self.finished_clean.emit()
        except Exception as exc:
            if not self._stop_requested:
                self.error.emit(str(exc))
        finally:
            if self._emitter is not None:
                self._emitter.stop()
            if self._rtsp_streamer is not None:
                self._rtsp_streamer.stop()


def read_tracks_summary(tracks_path: str) -> Optional[Dict]:
    """Quickly checks tracks JSON metadata without keeping large frames in memory."""
    try:
        with open(tracks_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {
            "source_video": data.get("source_video", ""),
            "total_frames": len(data.get("frames", [])),
            "fps": data.get("fps", 0.0),
            "width": data.get("width", 0),
            "height": data.get("height", 0),
            "duration_seconds": data.get("duration_seconds", 0.0),
        }
    except Exception:
        return None
