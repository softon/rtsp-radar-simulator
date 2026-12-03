# RTSP and Radar Simulator 🎥📡

A high-performance CLI utility that simulates both a **physical RTSP IP camera** and a **traffic millimeter-wave radar** (such as the **Nanoradar TCM863**) from standard MP4 video files.

Designed specifically for **ANPR (Automatic Number Plate Recognition)** and **Traffic Sensor Fusion** software development when physical radar and camera hardware are not yet available on-site.

---

## 🎯 Architecture & Purpose

```
                                +-----------------------------+
                                |      Input Video (MP4)      |
                                +--------------+--------------+
                                               |
                                +--------------v--------------+
                                |    YOLO + ByteTrack Model   |
                                +--------------+--------------+
                                               |
                    +--------------------------+--------------------------+
                    |                                                     |
                    v                                                     v
         +--------------------+                                +--------------------+
         |    RTSP Stream     |                                |  Radar Metrics Engine |
         | (MediaMTX + FFmpeg)|                                | (X, Y, Speed, Lane)|
         +----------+---------+                                +----------+---------+
                    |                                                     |
                    | rtsp://localhost:8554/live                          | UDP 127.0.0.1:9000
                    v                                                     v
         +--------------------------------------------------------------------------+
         |                         Your ANPR Application                            |
         |         - Reads video frames to detect & read license plates             |
         |         - Reads UDP radar packets for speed, distance & lane data        |
         |         - Fuses plate reading with radar velocity target                 |
         +--------------------------------------------------------------------------+
```

---

## 🚀 Key Features

- **Microsecond Clock Synchronization:** Matches video frame timestamps with radar UDP packet emissions so your ANPR fusion engine never drifts.
- **TCM863 Binary & JSON Protocols:**
  - `tcm863_binary`: Emulates the Nanoradar TCM863 80GHz traffic flow millimeter-wave radar binary packet structure.
  - `tcm863_json`: Plain JSON over UDP for easy inspection in Wireshark, netcat, or quick prototyping.
- **Zero-CPU Pass-Through Streaming:** Streams native H.264 / H.265 video with FFmpeg stream copying (`-c copy`) via MediaMTX.
- **Hardware-Accelerated Transcoding:** Supports NVIDIA NVENC (`h264_nvenc`) if H.264 transcoding is required for legacy ANPR engines.
- **Physics & Metric Estimation:** Automatically derives real-world coordinates ($X$ lateral offset, $Y$ longitudinal distance in meters), speeds (km/h), azimuth angles, and lane numbers from vehicle contact patches.
- **Precomputed & Live Modes:** Analyze once with YOLO offline to cache detections, then replay with 0% CPU/GPU overhead and 100% framerate stability.
- **Interactive Terminal UI:** Live dashboard built with `rich` showing packet counters, active tracks, and playback status.
- **Built-in Test Tools:** Includes a `listen` command to inspect decoded radar packets and an example consumer script.

---

## 🖥️ Quick Start — Desktop GUI (Recommended)

Launch the all-in-one Desktop GUI to browse videos, run YOLO analysis, start/stop the RTSP & Radar streams, and inspect the live bounding-box overlay and 2D radar scope in one window:

```bash
source .venv/bin/activate
python -m simulator.cli gui
```
*(Or `python -m simulator.gui`)*

---

## 🚀 Quick Start — CLI (Run in 2 Terminals)

### Terminal 1: Start the RTSP & Radar Simulator
```bash
# Activate virtual environment
source .venv/bin/activate

# Start RTSP camera (port 8554) and Radar UDP broadcast (port 9000)
python -m simulator.cli play --input sample.mp4 --tracks data/tracks.json
```

### Terminal 2: Launch the Visual Consumer Demo (Bounding Boxes + HUD)
```bash
# Activate virtual environment
source .venv/bin/activate

# Open the live sensor fusion window with vehicle bounding boxes & speed tags
python -m simulator.cli view
```
*(Alternatively, you can run `python -m examples.anpr_consumer_example`)*

---

## 🛠️ Installation & Setup

### Requirements
- **Linux / macOS / Windows**
- **Python 3.10+**
- **FFmpeg** on system PATH (`sudo apt install ffmpeg`)
- **NVIDIA GPU (optional but recommended)** for accelerated YOLO analysis and NVENC

### Setup Steps

```bash
# 1. Navigate to the repository
cd rtsp-radar-simulator

# 2. Activate the virtual environment
source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt
```

---

## 📖 CLI Command Reference

The CLI utility provides 5 commands:

| Command | Purpose | Example |
| :--- | :--- | :--- |
| **`gui`** | Launches the all-in-one Desktop GUI | `python -m simulator.cli gui` |
| **`play`** | Streams RTSP camera and broadcasts radar UDP packets | `python -m simulator.cli play` |
| **`view`** | Opens live camera preview with radar bounding boxes & speed tags | `python -m simulator.cli view` |
| **`listen`** | Terminal dashboard displaying raw decoded radar packets | `python -m simulator.cli listen` |
| **`analyze`** | (Optional) Re-analyzes a new video with YOLO and exports tracks | `python -m simulator.cli analyze -i video.mp4` |

---

### 1. `play` — Stream RTSP & Radar Server

Stream the RTSP feed and serve synchronized TCM873 (TCP) or TCM863 (UDP) radar packets:

```bash
python -m simulator.cli play --input sample.mp4 --tracks data/tracks.json
```

**Options:**
- `--rtsp-port`: Port for RTSP server (default: `8554`).
- `--rtsp-path`: RTSP stream path (default: `live` -> `rtsp://localhost:8554/live`).
- `--radar-host`: Bind IP for TCM873 TCP server, or destination host for UDP (default: `127.0.0.1`).
- `--radar-port`: Radar port (defaults: `50000` for `tcm873` TCP, `9000` for `tcm863_*` UDP).
- `--protocol`: Protocol format: `tcm873` (default, TCP Server), `tcm863_binary` (UDP), or `tcm863_json` (UDP).
- `--loop / --no-loop`: Continuously loop video (default: `--loop`).
- `--transcode / --copy`: Transcode to H.264 via NVENC instead of copy pass-through.

---

### 2. `view` — Visual Sensor Fusion Viewer (Bounding Boxes)

Launches the live video player with bounding boxes, speed tags, and tracking anchors:

```bash
python -m simulator.cli view
```
Or directly:
```bash
python -m examples.anpr_consumer_example
```

**Features:**
- Connects to both `rtsp://127.0.0.1:8554/live` and TCM873 TCP `127.0.0.1:50000` (with ground-to-pixel projection for bounding boxes).
- Bounding boxes color-coded by vehicle speed (Green = normal, Orange = moderate, Red = speeding > 80 km/h).
- Anchored telemetry badges: `[#ID] CLASS | SPEED km/h | DISTANCE m | LANE`.
- Semi-transparent HUD card with stream status and total tracked targets.

---

### 3. `listen` — Raw Packet Inspector

Connect to the TCM873 TCP server (or listen for UDP) and inspect decoded targets in a live terminal table:

```bash
python -m simulator.cli listen --port 50000 --protocol tcm873
```

---

### 4. `analyze` — Offline Video Tracker

If you have a new MP4 video you want to simulate, process it once with YOLO:

```bash
python -m simulator.cli analyze --input your_video.mp4 --output data/tracks.json
```

**Options:**
- `--input, -i`: Path to the video file.
- `--output, -o`: Path to the output tracks JSON.
- `--model, -m`: YOLO model weights (default: `models/yolo11n.pt`).
- `--device, -d`: Compute device (`cuda:0` or `cpu`).
- `--conf`: Detection confidence threshold (default: `0.35`).
- `--max-frames`: Limit processing to first $N$ frames (useful for quick tests).

---

## 📡 Nanoradar TCM873 Protocol (`tcm873`, Default)

Implemented according to [manuals/Communication Protocol.pdf](file:///home/shiburaj/My%20Projects/rtsp-radar-simulator/manuals/Communication%20Protocol.pdf) (V1.0.3):

- **Transport:** **TCP Server** (radar acts as server on port `50000` by default; ANPR software connects as a TCP client).
- **Radar Information Transmission (Big-Endian, `0xA5 0x5A`):**
  - **Summary Information (`0xA7 0x7A`, 35 bytes):** Target count ($N_1$), lane count ($N_2$), point cloud count ($N_3$), device timestamp, device ID, traffic status.
  - **Target Information (`0xA8 0x8A`, $5 + 40 \times N_1$ bytes):** 16-bit target ID (`[7:0]` + `[15:8]`), longitudinal distance ($0.1\text{ m}$), lateral distance ($0.1\text{ m}$), longitudinal & transverse velocity ($0.1\text{ m/s}$), TCM873 target type (`0=small`, `1=person`, `2=non-motor`, `3=medium`, `4=large`), lane (`1..12`), coil status (`0x4A51`/`0x5157`).
  - **Traffic Information (`0xA6 0x6A`, $5 + 17 \times N_2$ bytes):** Per-lane flow counts (large/medium/small), time/space occupancy, average speed ($\text{m/s}$), headway.
  - **Point Cloud Information (`0xA9 0x9A`, $5 + 10 \times N_3$ bytes):** Polar distance, angle, radial velocity, reflection intensity (enabled when `Detect_mode != 0` or enabled in GUI).
- **Bidirectional Control Commands:** Supports `getVer` (returns `1.0.3`), `getPara`, `setPara` (all Table 5.1 parameter codes), `reboot`, and factory reset (`0x11A = 0x55AA`).

*(Legacy UDP modes `tcm863_binary` and `tcm863_json` on port `9000` also remain available.)*

---

## 💻 Connecting with Your ANPR App

An example consumer is provided in [examples/anpr_consumer_example.py](file:///home/shiburaj/My%20Projects/rtsp-radar-simulator/examples/anpr_consumer_example.py).

### Python Snippet (TCM873 TCP Client):
```python
import cv2
import socket
from simulator.protocols.tcm873 import TCM873Protocol
from simulator.tcp_server import extract_tcm873_packets

# 1. Connect to video stream
cap = cv2.VideoCapture("rtsp://127.0.0.1:8554/live")

# 2. Connect to TCM873 Radar TCP Server
sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
sock.connect(("127.0.0.1", 50000))
proto = TCM873Protocol()
buf = bytearray()

# In your event loop:
buf.extend(sock.recv(8192))
for pkt in extract_tcm873_packets(buf):
    if pkt[4:6] == b"\xA7\x7A":
        radar_data = proto.decode(pkt)
        for target in radar_data["targets"]:
            print(
                f"Target #{target['id']}: Speed={target['speed_kmh']} km/h "
                f"({target['speed_mps']} m/s), Dist={target['y']}m, Lane={target['lane']}"
            )
```

---

## 📦 Building Standalone Executables (Ubuntu & Windows)

You can package the entire simulator (Python, PySide6 GUI, PyTorch, Ultralytics, OpenCV, YOLO weights, MediaMTX, and static FFmpeg) into a self-contained bundle so end users do **not** need to install Python, FFmpeg, or any dependencies on their machine.

### Build on Ubuntu (Linux x86_64)
```bash
chmod +x scripts/build_ubuntu.sh
./scripts/build_ubuntu.sh
```
Outputs:
- Executable folder: `dist/rtsp-radar-simulator/rtsp-radar-simulator`
- Distributable archive: `dist/rtsp-radar-simulator-ubuntu-x86_64.tar.gz`

To run on any Ubuntu machine (no installation needed):
```bash
tar -xzf rtsp-radar-simulator-ubuntu-x86_64.tar.gz
./rtsp-radar-simulator/rtsp-radar-simulator
```

### Build on Windows (x86_64)
Run on a Windows machine with Python 3.10+ installed (automatically downloads `mediamtx.exe`, bundles static `ffmpeg.exe` via `imageio-ffmpeg`, and packages everything):
```bat
scripts\build_windows.bat
```
Outputs:
- Executable folder: `dist\rtsp-radar-simulator\rtsp-radar-simulator.exe`
- Distributable archive: `dist\rtsp-radar-simulator-windows-x86_64.zip`

Double-click `rtsp-radar-simulator.exe` on any Windows PC to launch the Desktop GUI (or pass CLI arguments like `rtsp-radar-simulator.exe play`).

### Automated Cross-Platform Builds (GitHub Actions)
A workflow is included at [.github/workflows/build-executables.yml](file:///home/shiburaj/My%20Projects/rtsp-radar-simulator/.github/workflows/build-executables.yml) to build both the Ubuntu `.tar.gz` and Windows `.zip` bundles automatically.

---

## 📁 Repository Structure

```
rtsp-radar-simulator/
├── .github/workflows/
│   └── build-executables.yml    # CI workflow for Ubuntu & Windows builds
├── bin/
│   ├── mediamtx                 # Embedded RTSP server binary
│   └── mediamtx.yml             # RTSP server configuration
├── data/
│   └── tracks.json              # Precomputed radar & tracking cache
├── examples/
│   └── anpr_consumer_example.py # Example ANPR ingestion client
├── models/
│   ├── yolo11n.pt               # YOLO11 nano weights
│   └── yolov8n.pt               # YOLOv8 nano weights
├── packaging/
│   ├── launcher.py              # Frozen executable GUI/CLI entrypoint
│   └── rtsp_radar_simulator.spec# Cross-platform PyInstaller spec
├── scripts/
│   ├── build_ubuntu.sh          # Ubuntu standalone bundle builder
│   └── build_windows.bat        # Windows standalone bundle builder
├── simulator/
│   ├── cli.py                   # Main CLI entrypoint
│   ├── config.py                # System settings & road geometry
│   ├── detector.py              # YOLO + ByteTrack offline/live analyzer
│   ├── gui/                     # PySide6 Desktop GUI
│   ├── models.py                # RadarTarget & RadarFrame data classes
│   ├── projection.py            # Pixel-to-Ground coordinate & speed estimation
│   ├── protocols/
│   │   ├── base.py              # Base protocol interface
│   │   ├── tcm873.py            # Official Nanoradar TCM873 TCP protocol
│   │   ├── tcm863_binary.py     # Legacy TCM863 binary UDP serializer
│   │   └── tcm863_json.py       # JSON UDP serializer
│   ├── replay.py                # Shared synchronized track replay clock
│   ├── resources.py             # Cross-platform frozen/source path resolver
│   ├── rtsp_streamer.py         # MediaMTX + FFmpeg RTSP streaming manager
│   ├── tcp_server.py            # Multi-client TCM873 TCP radar server
│   ├── test_client.py           # Real-time packet test listener
│   └── udp_emitter.py           # UDP socket timing & broadcast engine
├── sample.mp4                   # 4K sample traffic video
├── requirements.txt             # Python package dependencies
└── README.md
```
