import atexit
import os
import signal
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Optional

class RTSPStreamer:
    """
    Manages the MediaMTX RTSP server and the FFmpeg video publisher.
    Streams input video in a seamless loop with exact presentation timestamps.
    """

    def __init__(
        self,
        mediamtx_bin: str = "bin/mediamtx",
        rtsp_port: int = 8554,
        rtsp_path: str = "live"
    ):
        self.mediamtx_bin = Path(mediamtx_bin)
        self.rtsp_port = rtsp_port
        self.rtsp_path = rtsp_path

        self._mediamtx_proc: Optional[subprocess.Popen] = None
        self._ffmpeg_proc: Optional[subprocess.Popen] = None
        self._temp_config: Optional[Path] = None

        atexit.register(self.stop)

    def __del__(self):
        self.stop()

    def is_port_in_use(self, port: int) -> bool:
        """Check if port is already bound."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            return s.connect_ex(("127.0.0.1", port)) == 0

    def _generate_config_content(self) -> str:
        # In RTP standard (RFC 3550), RTP port must be even, RTCP is RTP + 1 (odd)
        base_rtp = 8000 + (self.rtsp_port - 8554) * 2
        rtp_port = base_rtp if base_rtp % 2 == 0 else base_rtp + 1
        rtcp_port = rtp_port + 1
        return f"""# Auto-generated MediaMTX config for RTSP Radar Simulator
logLevel: warn
logDestinations: [stdout]

rtsp: yes
rtspAddress: :{self.rtsp_port}
rtpAddress: :{rtp_port}
rtcpAddress: :{rtcp_port}
rtspTransports: [tcp, udp]

hls: no
webrtc: no
api: no
moq: no
srt: no
rtmp: no

paths:
  all_others:
"""

    def start_mediamtx(self):
        """Starts the local MediaMTX server if not already running."""
        if self.is_port_in_use(self.rtsp_port):
            # Port already in use, assuming external or existing MediaMTX is active
            return

        if not self.mediamtx_bin.exists():
            raise FileNotFoundError(
                f"MediaMTX binary not found at {self.mediamtx_bin}. "
                "Ensure it exists in bin/ and is executable."
            )

        temp_file = tempfile.NamedTemporaryFile(mode="w", suffix=".yml", delete=False)
        temp_file.write(self._generate_config_content())
        temp_file.close()
        self._temp_config = Path(temp_file.name)

        cmd = [str(self.mediamtx_bin.resolve()), str(self._temp_config.resolve())]

        self._mediamtx_proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            preexec_fn=os.setsid
        )

        # Wait for MediaMTX to bind the RTSP port
        start_time = time.time()
        while time.time() - start_time < 5.0:
            if self.is_port_in_use(self.rtsp_port):
                return
            time.sleep(0.1)

        raise TimeoutError(f"MediaMTX failed to start on port {self.rtsp_port} within 5 seconds.")

    def start_streaming(
        self,
        video_path: str,
        loop: bool = True,
        transcode_h264: bool = False
    ) -> str:
        """
        Publishes the video file to MediaMTX via FFmpeg in real-time.
        Returns the published RTSP URL.
        """
        self.start_mediamtx()

        rtsp_url = f"rtsp://127.0.0.1:{self.rtsp_port}/{self.rtsp_path}"
        loop_flag = "-1" if loop else "0"

        # Construct FFmpeg command
        cmd = [
            "ffmpeg",
            "-re",                          # Read input at native framerate
            "-stream_loop", loop_flag,      # Infinite loop
            "-i", str(video_path),
            "-an"                           # Traffic radar videos don't need audio
        ]

        if transcode_h264:
            # Check for NVENC GPU acceleration
            cmd.extend([
                "-c:v", "h264_nvenc",
                "-preset", "p4",
                "-tune", "ull",             # Ultra-low latency
                "-g", "25",                 # 1s keyframe interval
            ])
        else:
            # Direct pass-through copy for 0% CPU usage
            cmd.extend(["-c:v", "copy"])

        cmd.extend([
            "-f", "rtsp",
            "-rtsp_transport", "tcp",
            rtsp_url
        ])

        self._ffmpeg_proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            preexec_fn=os.setsid
        )

        return rtsp_url

    def stop(self):
        """Stops both FFmpeg publisher and MediaMTX server cleanly."""
        try:
            atexit.unregister(self.stop)
        except Exception:
            pass
        if self._ffmpeg_proc:
            try:
                os.killpg(os.getpgid(self._ffmpeg_proc.pid), signal.SIGTERM)
                self._ffmpeg_proc.wait(timeout=2.0)
            except Exception:
                try:
                    os.killpg(os.getpgid(self._ffmpeg_proc.pid), signal.SIGKILL)
                except Exception:
                    pass
            self._ffmpeg_proc = None

        if self._mediamtx_proc:
            try:
                os.killpg(os.getpgid(self._mediamtx_proc.pid), signal.SIGTERM)
                self._mediamtx_proc.wait(timeout=2.0)
            except Exception:
                try:
                    os.killpg(os.getpgid(self._mediamtx_proc.pid), signal.SIGKILL)
                except Exception:
                    pass
            self._mediamtx_proc = None

        if self._temp_config and self._temp_config.exists():
            try:
                self._temp_config.unlink()
            except Exception:
                pass
            self._temp_config = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.stop()
