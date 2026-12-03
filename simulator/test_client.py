import socket
import time
from typing import Dict
from rich.console import Console
from rich.table import Table

from simulator.protocols import get_protocol
from simulator.tcp_server import extract_tcm873_packets


def _render_target_table(console: Console, decoded: Dict, packet_count: int, source_label: str):
    """Renders decoded radar target data into a Rich console table."""
    frame_id = decoded.get("frame_id", 0)
    targets = decoded.get("targets", [])
    ts_str = decoded.get("timestamp_str", "")
    header_extra = f" | {ts_str}" if ts_str else f" | Frame {frame_id}"

    table = Table(title=f"Radar Packet #{packet_count} ({source_label}{header_extra})")
    table.add_column("Target ID", justify="right", style="cyan")
    table.add_column("Class", style="magenta")
    table.add_column("Distance Y (m)", justify="right", style="green")
    table.add_column("Lateral X (m)", justify="right", style="yellow")
    table.add_column("Speed (km/h)", justify="right", style="bold red")
    table.add_column("Lane", justify="center", style="blue")
    table.add_column("Azimuth (°)", justify="right", style="dim")

    if not targets:
        table.add_row("-", "No targets", "-", "-", "-", "-", "-")
    else:
        for t in targets:
            speed = t.get("speed_kmh", 0.0)
            table.add_row(
                str(t.get("id")),
                str(t.get("class", "unknown")),
                f"{t.get('y', 0.0):.1f}",
                f"{t.get('x', 0.0):.1f}",
                f"{speed:.1f}",
                str(t.get("lane", "-")),
                f"{t.get('azimuth_deg', 0.0):.1f}",
            )

    console.clear()
    console.print(table)


def run_test_listener(
    host: str = "127.0.0.1",
    port: int = 50000,
    protocol_name: str = "tcm873",
    timeout: float = 30.0,
):
    """
    Connects to (TCP for TCM873) or listens for (UDP for TCM863) radar packets,
    decodes them, and displays a live Rich dashboard.
    """
    console = Console()
    protocol = get_protocol(protocol_name)
    is_tcp = protocol_name.lower().strip() in ("tcm873", "tcm873_tcp", "tcm873_binary")

    if is_tcp:
        _run_tcp_listener(console, protocol, host, port, protocol_name, timeout)
    else:
        _run_udp_listener(console, protocol, host, port, protocol_name, timeout)


def _run_tcp_listener(console: Console, protocol, host: str, port: int, protocol_name: str, timeout: float):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(5.0)
    console.print("[bold green]TCM873 TCP Radar Client Active[/bold green]")
    console.print(f"Connecting to [cyan]{host}:{port}[/cyan] ({protocol_name})...")

    try:
        sock.connect((host, port))
        sock.settimeout(2.0)
        console.print("[green]Connected! Waiting for radar frames...[/green] [dim](Ctrl+C to exit)[/dim]\n")

        buf = bytearray()
        packet_count = 0
        last_rx = time.time()

        while True:
            try:
                chunk = sock.recv(8192)
                if not chunk:
                    console.print("[yellow]Server closed TCP connection.[/yellow]")
                    break
                buf.extend(chunk)
                for pkt in extract_tcm873_packets(buf):
                    if len(pkt) >= 6 and pkt[4:6] == b"\xA7\x7A":
                        decoded = protocol.decode(pkt)
                        packet_count += 1
                        last_rx = time.time()
                        _render_target_table(console, decoded, packet_count, f"TCP {host}:{port}")
            except socket.timeout:
                if time.time() - last_rx > timeout:
                    console.print("[yellow]Timed out waiting for TCM873 packets.[/yellow]")
                    break
    except KeyboardInterrupt:
        console.print("\n[yellow]Listener stopped by user.[/yellow]")
    finally:
        sock.close()


def _run_udp_listener(console: Console, protocol, host: str, port: int, protocol_name: str, timeout: float):
    bind_host = "0.0.0.0" if host in ("127.0.0.1", "localhost") else host
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((bind_host, port))
    sock.settimeout(2.0)

    console.print("[bold green]UDP Radar Listener Active[/bold green]")
    console.print(f"Listening on [cyan]{bind_host}:{port}[/cyan] using [magenta]{protocol_name}[/magenta] protocol...")
    console.print("[dim]Press Ctrl+C to exit.[/dim]\n")

    start_time = time.time()
    packet_count = 0

    try:
        while True:
            try:
                data, addr = sock.recvfrom(4096)
                packet_count += 1
                decoded = protocol.decode(data)
                _render_target_table(console, decoded, packet_count, f"UDP {addr[0]}:{addr[1]}")
            except socket.timeout:
                if time.time() - start_time > timeout:
                    console.print("[yellow]Listener timed out waiting for packets.[/yellow]")
                    break
    except KeyboardInterrupt:
        console.print("\n[yellow]Listener stopped by user.[/yellow]")
    finally:
        sock.close()
