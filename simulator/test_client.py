import socket
import time
from typing import Optional
from rich.console import Console
from rich.table import Table
from rich.live import Live

from simulator.protocols import get_protocol
from simulator.protocols.base import BaseRadarProtocol

def run_test_listener(
    host: str = "0.0.0.0",
    port: int = 9000,
    protocol_name: str = "tcm863_binary",
    timeout: float = 30.0
):
    """
    Listens for incoming radar UDP packets, decodes them, and displays a live Rich dashboard.
    """
    console = Console()
    protocol = get_protocol(protocol_name)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((host, port))
    sock.settimeout(2.0)

    console.print(f"[bold green]Radar Listener Active[/bold green]")
    console.print(f"Listening on [cyan]{host}:{port}[/cyan] using [magenta]{protocol_name}[/magenta] protocol...")
    console.print("[dim]Press Ctrl+C to exit.[/dim]\n")

    start_time = time.time()
    packet_count = 0

    try:
        while True:
            try:
                data, addr = sock.recvfrom(4096)
                packet_count += 1
                decoded = protocol.decode(data)

                frame_id = decoded.get("frame_id", 0)
                targets = decoded.get("targets", [])

                table = Table(title=f"Radar Packet #{packet_count} (Frame {frame_id} from {addr[0]}:{addr[1]})")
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
                        speed_str = f"{speed:.1f}"
                        table.add_row(
                            str(t.get("id")),
                            str(t.get("class", "unknown")),
                            f"{t.get('y', 0.0):.1f}",
                            f"{t.get('x', 0.0):.1f}",
                            speed_str,
                            str(t.get("lane", "-")),
                            f"{t.get('azimuth_deg', 0.0):.1f}"
                        )

                console.clear()
                console.print(table)

            except socket.timeout:
                if time.time() - start_time > timeout:
                    console.print("[yellow]Listener timed out waiting for packets.[/yellow]")
                    break
                continue

    except KeyboardInterrupt:
        console.print("\n[yellow]Listener stopped by user.[/yellow]")
    finally:
        sock.close()
