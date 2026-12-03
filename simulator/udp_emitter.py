import socket
from typing import Callable, Optional

from simulator.models import RadarFrame
from simulator.protocols import get_protocol
from simulator.protocols.base import BaseRadarProtocol
from simulator.replay import load_radar_frames, run_timed_replay


class UDPRadarEmitter:
    """
    Transmits simulated RadarFrames over UDP sockets with microsecond-precision timing.
    Supports looping, unicast, and broadcast modes (legacy TCM863 UDP / JSON modes).
    """

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 9000,
        protocol: Optional[BaseRadarProtocol] = None,
    ):
        self.host = host
        self.port = port
        self.protocol = protocol or get_protocol("tcm863_binary")

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)

        self._is_running = False
        self.total_packets_sent = 0

    @property
    def client_count(self) -> int:
        return 1  # Connectionless UDP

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
        on_frame_sent: Optional[Callable[[RadarFrame, int], None]] = None,
    ):
        """Replays pre-computed radar tracks in exact real-time sync with video clock."""
        radar_frames, _ = load_radar_frames(tracks_file)
        self._is_running = True
        run_timed_replay(
            radar_frames=radar_frames,
            send_fn=self.send_frame,
            is_running_fn=lambda: self._is_running,
            loop=loop,
            rate_scale=rate_scale,
            on_frame_sent=on_frame_sent,
        )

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
