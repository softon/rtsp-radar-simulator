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

### 1. `play` — Stream RTSP & Radar UDP

Stream the RTSP feed and broadcast synchronized radar packets:

```bash
python -m simulator.cli play --input sample.mp4 --tracks data/tracks.json
```

**Options:**
- `--rtsp-port`: Port for RTSP server (default: `8554`).
- `--rtsp-path`: RTSP stream path (default: `live` -> `rtsp://localhost:8554/live`).
- `--radar-host`: Destination host for UDP radar packets (default: `127.0.0.1` or `255.255.255.255` for LAN broadcast).
- `--radar-port`: Destination UDP port (default: `9000`).
- `--protocol`: Protocol format: `tcm863_binary` (default) or `tcm863_json`.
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
- Bounding boxes color-coded by vehicle speed (Green = normal, Orange = moderate, Red = speeding > 80 km/h).
- Anchored telemetry badges: `[#ID] CLASS | SPEED km/h | DISTANCE m | LANE`.
- Semi-transparent HUD card with stream status and total tracked targets.

---

### 3. `listen` — Raw Packet Inspector

Inspect raw decoded radar packets in an interactive terminal table:

```bash
python -m simulator.cli listen --port 9000 --protocol tcm863_binary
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

## 📡 TCM863 Radar Packet Specification

### Binary Format (`tcm863_binary`)

Packets are transmitted via UDP to port `9000` (configurable).

| Field | Type | Size | Description |
| :--- | :--- | :--- | :--- |
| **Magic Header** | `bytes` | 2 | `0xAA 0x55` |
| **Protocol Version** | `uint8` | 1 | `0x01` |
| **Frame Counter** | `uint32` | 4 | Monotonically increasing sequence number (Big-Endian) |
| **Timestamp** | `uint32` | 4 | Milliseconds elapsed since stream start |
| **Target Count ($N$)** | `uint8` | 1 | Number of active targets in this frame (0–128) |
| **Target Array** | `records` | $N \times 16$ | Repeated 16-byte record per target *(see below)* |
| **Checksum** | `uint16` | 2 | Sum of preceding bytes modulo 65536 |
| **Magic Tail** | `bytes` | 2 | `0x0D 0x0A` (`\r\n`) |

#### Target Record Structure (16 Bytes):
- `Target ID` (`uint16`, 2B): Unique vehicle track identifier.
- `Distance Y` (`int16`, 2B): Longitudinal distance ahead in meters (scale: $\times 10$, e.g., $450 = 45.0\text{ m}$).
- `Distance X` (`int16`, 2B): Lateral displacement in meters (scale: $\times 10$, signed, negative = left).
- `Speed` (`int16`, 2B): Velocity in km/h (scale: $\times 10$, e.g., $625 = 62.5\text{ km/h}$).
- `Azimuth` (`int16`, 2B): Angle from radar centerline in degrees (scale: $\times 10$).
- `Lane ID` (`uint8`, 1B): Lane number (1, 2, 3...).
- `Class ID` (`uint8`, 1B): Target classification (`1=car`, `2=truck`, `3=bus`, `4=motorcycle`, `5=person`).
- `Confidence` (`uint8`, 1B): Track confidence score (0–100).
- `Reserved` (`bytes`, 3B): Padding bytes (`0x00 0x00 0x00`).

---

### JSON Format (`tcm863_json`)

```json
{
  "radar_model": "TCM863",
  "frame_id": 142,
  "timestamp": 5.68,
  "target_count": 2,
  "targets": [
    {
      "id": 12,
      "x": -3.5,
      "y": 42.1,
      "speed_kmh": 68.4,
      "azimuth_deg": -4.8,
      "lane": 2,
      "class": "car",
      "confidence": 0.91
    }
  ]
}
```

---

## 💻 Connecting with Your ANPR App

An example consumer is provided in [examples/anpr_consumer_example.py](file:///home/shiburaj/My%20Projects/rtsp-radar-simulator/examples/anpr_consumer_example.py).

### Python Snippet:
```python
import cv2
import socket
from simulator.protocols.tcm863_binary import TCM863BinaryProtocol

# 1. Connect to video stream
cap = cv2.VideoCapture("rtsp://localhost:8554/live")

# 2. Bind UDP radar socket
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("0.0.0.0", 9000))
proto = TCM863BinaryProtocol()

# In your event loop:
packet, _ = sock.recvfrom(4096)
radar_data = proto.decode(packet)

for target in radar_data["targets"]:
    print(f"Target #{target['id']}: Speed={target['speed_kmh']} km/h, Dist={target['y']}m, Lane={target['lane']}")
```

---

## 📁 Repository Structure

```
rtsp-radar-simulator/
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
├── simulator/
│   ├── cli.py                   # Main CLI entrypoint
│   ├── config.py                # System settings & road geometry
│   ├── detector.py              # YOLO + ByteTrack offline/live analyzer
│   ├── models.py                # RadarTarget & RadarFrame data classes
│   ├── projection.py            # Pixel-to-Ground coordinate & speed estimation
│   ├── protocols/
│   │   ├── base.py              # Base protocol interface
│   │   ├── tcm863_binary.py     # Nanoradar TCM863 binary UDP serializer
│   │   └── tcm863_json.py       # JSON UDP serializer
│   ├── rtsp_streamer.py         # MediaMTX + FFmpeg RTSP streaming manager
│   ├── test_client.py           # Real-time packet test listener
│   └── udp_emitter.py           # UDP socket timing & broadcast engine
├── sample.mp4                   # 4K sample traffic video
├── requirements.txt             # Python package dependencies
└── README.md
```
