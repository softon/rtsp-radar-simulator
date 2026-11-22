import json
import socket
import time
from pathlib import Path
from typing import Dict, List, Optional, Callable

from simulator.models import RadarFrame, RadarTarget
from simulator.protocols.base import BaseRadarProtocol
from simulator.protocols import get_protocol

class UDPRadarEmitter:
    """
    Transmits simulated RadarFrames over UDP sockets with microsecond-precision timing.
    Supports looping, unicast, and broadcast modes.
    """

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 9000,
        protocol: Optional[BaseRadarProtocol] = None
    ):
        self.host = host
        self.port = port
        self.protocol = protocol or get_protocol("tcm863_binary")

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # Enable UDP broadcast in case host is 255.255.255.255 or subnet broadcast
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)

        self._is_running = False
        self.total_packets_sent = 0

    def send_frame(self, frame: RadarFrame) -> int:
        """Encodes and sends a single RadarFrame over UDP. Returns bytes sent."""
        if not self._is_running:
            return 0
        try:
            data = self.protocol.encode(frame)
            sent = self.sock.sendto(data, (self.host, self.port))
            self.total_packets_sent += 1
            return sent
        except (OSError, socket.error):
            return 0

    def replay_tracks(
        self,
        tracks_file: str,
        loop: bool = True,
        rate_scale: float = 1.0,
        on_frame_sent: Optional[Callable[[RadarFrame, int], None]] = None
    ):
        """
        Replays pre-computed radar tracks in exact real-time sync with video clock.
        """
        with open(tracks_file, "r", encoding="utf-8") as f:
            data = json.load(f)

        raw_frames = data.get("frames", [])
        if not raw_frames:
            raise ValueError("No frames found in tracks file.")

        fps = float(data.get("fps", 25.0))
        duration = float(data.get("duration_seconds", len(raw_frames) / fps))

        # Convert raw JSON frame dicts into typed RadarFrame objects
        radar_frames: List[RadarFrame] = []
        for rf in raw_frames:
            targets = [
                RadarTarget(
                    id=t["id"],
                    x=t["x"],
                    y=t["y"],
                    speed_kmh=t["speed_kmh"],
                    lane=t["lane"],
                    target_class=t.get("target_class", t.get("class", "vehicle")),
                    class_id=t.get("class_id", 1),
                    azimuth_deg=t.get("azimuth_deg", 0.0),
                    confidence=t.get("confidence", 0.9),
                    bbox=t.get("bbox", [0, 0, 0, 0])
                )
                for t in rf.get("targets", [])
            ]
            radar_frames.append(RadarFrame(
                frame_id=rf["frame_id"],
                timestamp=rf["timestamp"],
                targets=targets
            ))

        self._is_running = True
        loop_count = 0

        while self._is_running:
            start_wall_time = time.perf_counter()

            for frame in radar_frames:
                if not self._is_running:
                    break

                target_time = frame.timestamp / rate_scale
                elapsed = time.perf_counter() - start_wall_time
                sleep_needed = target_time - elapsed

                if sleep_needed > 0.001:
                    time.sleep(sleep_needed)

                self.send_frame(frame)
                if on_frame_sent:
                    on_frame_sent(frame, loop_count)

            loop_count += 1
            if not loop:
                break

    def stop(self):
        self._is_running = False
        try:
            self.sock.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.stop()
