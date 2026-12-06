# RTSP and Radar Simulator

A desktop GUI and CLI tool that simulates a synchronized **RTSP IP camera** and a **Nanoradar TCM873 millimeter-wave traffic radar** from MP4 video files.

Built for developing and testing **ANPR** and **Radar–Vision Sensor Fusion** software when physical camera and radar hardware are not available.

---

## How It Works

1. **Video Analysis:** Runs YOLO (`yolo11s.pt`) + ByteTrack on an MP4 video to detect vehicles, smooth class labels, and estimate ground-plane coordinates, lane numbers, and speeds using pinhole camera geometry.
2. **Synchronized Playback:** Streams the video over RTSP (`rtsp://127.0.0.1:8554/live` via MediaMTX + FFmpeg) while serving real-time **TCM873 TCP** radar packets (`tcp://127.0.0.1:50000`, with legacy `tcm863_binary` / `tcm863_json` UDP also supported).

---

## Quick Start

### Option A: Interactive Wizard (Easiest)
```bash
./run.sh
```
Choose from the menu to launch the Desktop GUI, analyze a video, start the CLI simulator, inspect radar packets, open the bounding-box viewer, or build the standalone executable.

### Option B: Desktop GUI
```bash
source .venv/bin/activate
python -m simulator.cli gui
```

### Option C: CLI Commands
```bash
source .venv/bin/activate

# 1. (Optional) Analyze a new video
python -m simulator.cli analyze --input sample.mp4 --output data/tracks.json

# 2. Start RTSP camera + TCM873 radar server
python -m simulator.cli play --input sample.mp4 --tracks data/tracks.json

# 3. View live bounding-box overlay or inspect raw radar packets (in another terminal)
python -m simulator.cli view
python -m simulator.cli listen
```

---

## Setup

**Requirements:** Linux or Windows, Python 3.10+, and an NVIDIA GPU (optional, falls back to CPU).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

---

## Building Standalone Executables

Package everything (Python, GUI, PyTorch, YOLO weights, MediaMTX, and static FFmpeg) into a self-contained bundle with no host dependencies required:

- **Ubuntu:** `./scripts/build_ubuntu.sh` → `dist/rtsp-radar-simulator/rtsp-radar-simulator`
- **Windows:** `scripts\build_windows.bat` → `dist\rtsp-radar-simulator\rtsp-radar-simulator.exe`
- **CI:** Automated Ubuntu & Windows builds are configured in [.github/workflows/build-executables.yml](.github/workflows/build-executables.yml).

---

## Further Documentation

- **TCM873 Protocol Spec:** [manuals/Communication Protocol.pdf](manuals/Communication%20Protocol.pdf)
- **Example ANPR Consumer:** [examples/anpr_consumer_example.py](examples/anpr_consumer_example.py)
- **Classification & Fine-Tuning Guide:** [docs/VEHICLE_CLASSIFICATION_GUIDE.md](docs/VEHICLE_CLASSIFICATION_GUIDE.md)
