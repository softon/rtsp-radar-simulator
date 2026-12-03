"""
Multi-client TCP Server simulating the Nanoradar TCM873 radar unit (Section 2.1).
- Radar listens as TCP server (default 50000).
- Clients connect via TCP to receive Radar Information Transmission frames (Table 4-11)
  and may issue configuration/query commands (getVer, getPara, setPara, reboot).
"""

import selectors
import socket
import struct
import threading
from typing import Callable, Dict, Optional

from simulator.models import RadarFrame
from simulator.protocols.base import BaseRadarProtocol
from simulator.protocols.tcm873 import TCM873Protocol
from simulator.replay import load_radar_frames, run_timed_replay


def extract_tcm873_packets(buffer: bytearray) -> list:
    """
    Extracts complete TCM873 Radar Information packets (0xA5 0x5A + uint16 len + body + 1B chk)
    from a streaming TCP byte buffer.
    """
    packets = []
    while True:
        idx = buffer.find(b"\xA5\x5A")
        if idx == -1:
            buffer.clear()
            break
        if idx > 0:
            del buffer[:idx]

        if len(buffer) < 6:
            break

        # Distinguish Radar Information Transmission (bytes 4..5 == 0xA7 0x7A)
        if buffer[4:6] == b"\xA7\x7A":
            total_len = struct.unpack_from(">H", buffer, 2)[0]
            pkt_size = 4 + total_len + 1
            if len(buffer) < pkt_size:
                break
            packets.append(bytes(buffer[:pkt_size]))
            del buffer[:pkt_size]
        else:
            # Command reply packet (24-byte header + little-endian param length at bytes 20..23)
            if len(buffer) < 24:
                break
            param_len = struct.unpack_from("<I", buffer, 20)[0]
            pkt_size = 24 + param_len
            if len(buffer) < pkt_size:
                break
            packets.append(bytes(buffer[:pkt_size]))
            del buffer[:pkt_size]
    return packets


class TCPRadarServer:
    """TCP Server radar emitter compatible with Nanoradar TCM873 clients."""

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = 50000,
        protocol: Optional[BaseRadarProtocol] = None,
    ):
        self.host = host
        self.port = port
        self.protocol = protocol or TCM873Protocol()

        self._server_sock: Optional[socket.socket] = None
        self._selector = selectors.DefaultSelector()
        self._clients: Dict[socket.socket, bytearray] = {}
        self._clients_lock = threading.Lock()

        self._is_running = False
        self._io_thread: Optional[threading.Thread] = None
        self.total_packets_sent = 0

    @property
    def client_count(self) -> int:
        with self._clients_lock:
            return len(self._clients)

    def start_server(self):
        """Binds TCP listening socket and launches non-blocking accept/command loop."""
        if self._server_sock is not None:
            return

        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host, self.port))
        srv.listen(16)
        srv.setblocking(False)

        self._server_sock = srv
        self._selector.register(srv, selectors.EVENT_READ, data=None)
        self._is_running = True

        self._io_thread = threading.Thread(target=self._io_loop, daemon=True)
        self._io_thread.start()

    def _io_loop(self):
        while self._is_running:
            try:
                events = self._selector.select(timeout=0.1)
            except Exception:
                break

            for key, _ in events:
                if key.data is None:
                    self._accept_client(key.fileobj)
                else:
                    self._read_client(key.fileobj)

    def _accept_client(self, srv_sock: socket.socket):
        try:
            conn, _ = srv_sock.accept()
            conn.setblocking(False)
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            with self._clients_lock:
                self._clients[conn] = bytearray()
            self._selector.register(conn, selectors.EVENT_READ, data="client")
        except Exception:
            pass

    def _read_client(self, conn: socket.socket):
        try:
            chunk = conn.recv(4096)
        except (ConnectionResetError, OSError):
            self._drop_client(conn)
            return

        if not chunk:
            self._drop_client(conn)
            return

        with self._clients_lock:
            buf = self._clients.get(conn)
        if buf is None:
            return
        buf.extend(chunk)

        if hasattr(self.protocol, "handle_command"):
            for pkt in extract_tcm873_packets(buf):
                reply = self.protocol.handle_command(pkt)
                if reply:
                    try:
                        conn.sendall(reply)
                    except OSError:
                        self._drop_client(conn)
                        break

    def _drop_client(self, conn: socket.socket):
        try:
            self._selector.unregister(conn)
        except Exception:
            pass
        with self._clients_lock:
            self._clients.pop(conn, None)
        try:
            conn.close()
        except Exception:
            pass

    def send_frame(self, frame: RadarFrame) -> int:
        """Encodes frame and transmits it to all connected TCP clients."""
        if not self._is_running:
            return 0
        data = self.protocol.encode(frame)
        self.total_packets_sent += 1

        with self._clients_lock:
            clients = list(self._clients.keys())

        for conn in clients:
            try:
                conn.sendall(data)
            except OSError:
                self._drop_client(conn)
        return len(data)

    def replay_tracks(
        self,
        tracks_file: str,
        loop: bool = True,
        rate_scale: float = 1.0,
        on_frame_sent: Optional[Callable[[RadarFrame, int], None]] = None,
    ):
        """Starts TCP server (if not started) and replays precomputed tracks in real time."""
        self.start_server()
        radar_frames, _ = load_radar_frames(tracks_file)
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
        if self._io_thread and self._io_thread.is_alive():
            self._io_thread.join(timeout=1.0)
        with self._clients_lock:
            clients = list(self._clients.keys())
        for conn in clients:
            self._drop_client(conn)
        if self._server_sock is not None:
            try:
                self._selector.unregister(self._server_sock)
            except Exception:
                pass
            try:
                self._server_sock.close()
            except Exception:
                pass
            self._server_sock = None
        try:
            self._selector.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.stop()
