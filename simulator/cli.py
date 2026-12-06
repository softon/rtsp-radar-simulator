import sys
import time
import threading
from pathlib import Path
import click
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, BarColumn, TextColumn, TimeRemainingColumn
from rich.panel import Panel
from rich.table import Table
from rich.live import Live

from simulator.config import SimulatorConfig
from simulator.detector import RadarDetector
from simulator.rtsp_streamer import RTSPStreamer
from simulator.tcp_server import TCPRadarServer
from simulator.udp_emitter import UDPRadarEmitter
from simulator.protocols import get_protocol
from simulator.test_client import run_test_listener

console = Console()

@click.group()
def cli():
    """RTSP and Radar TCM863 Simulator CLI tool."""
    pass

@cli.command("analyze")
@click.option("--input", "-i", "video_path", default="sample.mp4", show_default=True, help="Input video file path.")
@click.option("--output", "-o", "output_path", default="data/tracks.json", show_default=True, help="Output tracks JSON file path.")
@click.option("--model", "-m", default="models/yolo11s.pt", show_default=True, help="YOLO model path.")
@click.option("--device", "-d", default="cuda:0", show_default=True, help="Compute device ('cuda:0' or 'cpu').")
@click.option("--conf", default=0.35, show_default=True, help="YOLO confidence threshold.")
@click.option("--imgsz", default=1280, show_default=True, type=int, help="YOLO inference resolution (e.g. 640, 960, 1280).")
@click.option("--max-frames", default=None, type=int, help="Optional maximum number of frames to process (useful for testing).")
def analyze_cmd(video_path: str, output_path: str, model: str, device: str, conf: float, imgsz: int, max_frames: int):
    """
    Step 1: Analyzes video offline using YOLO + ByteTrack, maps coordinates,
    computes speeds, and exports synchronized radar tracks.
    """
    console.print(Panel.fit(
        f"[bold cyan]Radar & RTSP Precompute Analyzer[/bold cyan]\n"
        f"Input Video: [yellow]{video_path}[/yellow]\n"
        f"Output Cache: [green]{output_path}[/green]\n"
        f"Model: [magenta]{model}[/magenta] (Device: {device}, imgsz: {imgsz})" +
        (f"\nLimit: [yellow]{max_frames} frames[/yellow]" if max_frames else ""),
        title="Analysis Configuration"
    ))

    config = SimulatorConfig(
        model_path=model,
        device=device,
        conf_threshold=conf,
        imgsz=imgsz
    )

    try:
        detector = RadarDetector(config)
    except Exception as e:
        console.print(f"[bold red]Failed to initialize detector:[/bold red] {e}")
        sys.exit(1)

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
        TextColumn("({task.completed}/{task.total} frames)"),
        TimeRemainingColumn(),
        console=console
    ) as progress:
        task = progress.add_task("[cyan]Processing video...", total=100)

        def progress_cb(current, total, target_count):
            progress.update(task, total=total, completed=current, description=f"[cyan]Tracking vehicles... ({target_count} active targets)")

        start_t = time.time()
        try:
            detector.analyze_video(video_path, output_path, max_frames=max_frames, progress_callback=progress_cb)
            elapsed = time.time() - start_t
            console.print(f"[bold green]✔ Analysis complete in {elapsed:.1f}s![/bold green] Saved to: [cyan]{output_path}[/cyan]")
        except Exception as e:
            console.print(f"[bold red]Error during analysis:[/bold red] {e}")
            sys.exit(1)


@cli.command("play")
@click.option("--input", "-i", "video_path", default="sample.mp4", show_default=True, help="Input video file path.")
@click.option("--tracks", "-t", "tracks_path", default="data/tracks.json", show_default=True, help="Pre-computed tracks JSON file.")
@click.option("--rtsp-port", default=8554, show_default=True, help="RTSP server port.")
@click.option("--rtsp-path", default="live", show_default=True, help="RTSP stream path name.")
@click.option("--radar-host", default="127.0.0.1", show_default=True, help="Radar server bind IP (TCP) or target IP (UDP).")
@click.option("--radar-port", default=None, type=int, help="Radar port (defaults: 50000 for tcm873 TCP, 9000 for UDP).")
@click.option("--protocol", default="tcm873", type=click.Choice(["tcm873", "tcm863_binary", "tcm863_json"]), show_default=True, help="Radar packet protocol.")
@click.option("--loop/--no-loop", default=True, show_default=True, help="Continuously loop stream.")
@click.option("--transcode/--copy", default=False, show_default=True, help="Transcode to H.264 (NVENC) instead of copy.")
def play_cmd(
    video_path: str,
    tracks_path: str,
    rtsp_port: int,
    rtsp_path: str,
    radar_host: str,
    radar_port: int,
    protocol: str,
    loop: bool,
    transcode: bool
):
    """
    Step 2: Publishes RTSP video stream and serves synchronized TCM873/TCM863 radar packets.
    """
    tracks_file = Path(tracks_path)
    if not tracks_file.exists():
        console.print(f"[bold red]Tracks file not found at {tracks_path}![/bold red]")
        console.print("Run [cyan]analyze[/cyan] first: [green]python -m simulator.cli analyze[/green]")
        sys.exit(1)

    is_tcp = protocol == "tcm873"
    if radar_port is None:
        radar_port = 50000 if is_tcp else 9000

    rtsp_streamer = RTSPStreamer(rtsp_port=rtsp_port, rtsp_path=rtsp_path)
    proto_obj = get_protocol(protocol)
    if is_tcp:
        emitter = TCPRadarServer(host=radar_host, port=radar_port, protocol=proto_obj)
        radar_endpoint = f"tcp://{radar_host}:{radar_port} (TCP Server)"
    else:
        emitter = UDPRadarEmitter(host=radar_host, port=radar_port, protocol=proto_obj)
        radar_endpoint = f"udp://{radar_host}:{radar_port} (UDP)"

    import signal
    def sig_handler(signum, frame):
        emitter.stop()
        rtsp_streamer.stop()
        sys.exit(0)
    signal.signal(signal.SIGTERM, sig_handler)

    try:
        console.print("[dim]Starting MediaMTX RTSP server and FFmpeg publisher...[/dim]")
        rtsp_url = rtsp_streamer.start_streaming(video_path, loop=loop, transcode_h264=transcode)

        console.print(Panel(
            f"[bold green]RTSP and Radar Simulator Running[/bold green]\n\n"
            f"📹 [bold]Camera RTSP URL:[/bold] [cyan]{rtsp_url}[/cyan]\n"
            f"📡 [bold]Radar Endpoint:[/bold] [yellow]{radar_endpoint}[/yellow]\n"
            f"📦 [bold]Radar Protocol:[/bold] [magenta]{protocol}[/magenta]\n"
            f"🔄 [bold]Loop Mode:[/bold] {'Enabled' if loop else 'Disabled'}\n\n"
            f"[dim]Connect your ANPR app to both endpoints. Press Ctrl+C to stop.[/dim]",
            title="Simulator Active"
        ))

        stats = {
            "packets": 0,
            "current_frame": 0,
            "target_count": 0,
            "loop_count": 0,
            "targets": []
        }

        def on_frame(frame, loop_idx):
            stats["packets"] += 1
            stats["current_frame"] = frame.frame_id
            stats["target_count"] = len(frame.targets)
            stats["loop_count"] = loop_idx
            stats["targets"] = frame.targets

        replay_thread = threading.Thread(
            target=emitter.replay_tracks,
            args=(tracks_path,),
            kwargs={"loop": loop, "on_frame_sent": on_frame},
            daemon=True
        )
        replay_thread.start()

        with Live(console=console, refresh_per_second=4) as live_view:
            while replay_thread.is_alive():
                table = Table(title=f"Live Simulation Status (Loop #{stats['loop_count'] + 1})")
                table.add_column("Property", style="bold")
                table.add_column("Value")

                table.add_row("RTSP URL", f"[cyan]{rtsp_url}[/cyan]")
                table.add_row("Radar Endpoint", f"[yellow]{radar_endpoint}[/yellow]")
                if is_tcp:
                    table.add_row("Connected TCP Clients", str(emitter.client_count))
                table.add_row("Packets Sent", str(stats["packets"]))
                table.add_row("Current Video Frame", str(stats["current_frame"]))
                table.add_row("Active Radar Targets", f"[bold green]{stats['target_count']}[/bold green]")

                if stats["targets"]:
                    target_summary = ", ".join(
                        f"ID {t.id} ({t.target_class}: {t.speed_kmh}km/h)"
                        for t in stats["targets"][:4]
                    )
                    if len(stats["targets"]) > 4:
                        target_summary += f" + {len(stats['targets']) - 4} more"
                    table.add_row("Tracked Vehicles", target_summary)

                live_view.update(table)
                time.sleep(0.25)

    except KeyboardInterrupt:
        console.print("\n[yellow]Stopping simulator...[/yellow]")
    finally:
        emitter.stop()
        rtsp_streamer.stop()
        console.print("[green]Simulator stopped cleanly.[/green]")


@cli.command("listen")
@click.option("--host", "-h", default="127.0.0.1", show_default=True, help="Radar server IP (TCP) or bind IP (UDP).")
@click.option("--port", "-p", default=None, type=int, help="Radar port (defaults: 50000 for tcm873 TCP, 9000 for UDP).")
@click.option("--protocol", default="tcm873", type=click.Choice(["tcm873", "tcm863_binary", "tcm863_json"]), show_default=True, help="Packet protocol format.")
def listen_cmd(host: str, port: int, protocol: str):
    """
    Test tool: Connects to TCM873 TCP server (or listens for UDP) and displays live decoded targets.
    """
    if port is None:
        port = 50000 if protocol == "tcm873" else 9000
    run_test_listener(host=host, port=port, protocol_name=protocol)


@cli.command("view")
@click.option("--rtsp-url", default="rtsp://127.0.0.1:8554/live", show_default=True, help="RTSP camera stream URL.")
@click.option("--radar-host", default="127.0.0.1", show_default=True, help="Radar server IP (for TCM873 TCP).")
@click.option("--radar-port", default=None, type=int, help="Radar port (defaults: 50000 for tcm873 TCP, 9000 for UDP).")
@click.option("--protocol", default="tcm873", type=click.Choice(["tcm873", "tcm863_binary", "tcm863_json"]), show_default=True, help="Radar packet protocol.")
def view_cmd(rtsp_url: str, radar_host: str, radar_port: int, protocol: str):
    """
    Visual Sensor Fusion Demo: Displays RTSP camera feed with real-time radar bounding boxes,
    speed tags, and telemetry overlays.
    """
    if radar_port is None:
        radar_port = 50000 if protocol == "tcm873" else 9000
    from examples.anpr_consumer_example import main as run_consumer
    run_consumer(rtsp_url=rtsp_url, radar_host=radar_host, radar_port=radar_port, protocol_name=protocol)


@cli.command("gui")
def gui_cmd():
    """
    Launch the Desktop GUI application for easy configuration, analysis, and simulation.
    """
    from simulator.gui import launch_gui
    launch_gui()


if __name__ == "__main__":
    cli()
