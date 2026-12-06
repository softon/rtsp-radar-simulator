# -*- mode: python ; coding: utf-8 -*-
"""
Cross-platform PyInstaller spec for RTSP & TCM873 Radar Simulator (Ubuntu & Windows).
Produces a self-contained bundle including Python, PySide6, PyTorch, Ultralytics,
OpenCV, MediaMTX, static FFmpeg (via imageio-ffmpeg), and YOLO model weights.
"""

import os
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent

datas = []
datas += collect_data_files("ultralytics")
datas += collect_data_files("imageio_ffmpeg")

# Bundle YOLO weights
for model_file in ("yolo11s.pt", "yolo11n.pt", "yolov8n.pt"):
    m_path = ROOT / "models" / model_file
    if m_path.exists():
        datas.append((str(m_path), "models"))

# Bundle precomputed sample tracks if present
tracks_path = ROOT / "data" / "tracks.json"
if tracks_path.exists():
    datas.append((str(tracks_path), "data"))

# Bundle platform-specific MediaMTX binary
binaries = []
mtx_name = "mediamtx.exe" if os.name == "nt" else "mediamtx"
mtx_path = ROOT / "bin" / mtx_name
if mtx_path.exists():
    binaries.append((str(mtx_path), "bin"))

hiddenimports = [
    "simulator",
    "simulator.cli",
    "simulator.config",
    "simulator.detector",
    "simulator.models",
    "simulator.projection",
    "simulator.replay",
    "simulator.resources",
    "simulator.rtsp_streamer",
    "simulator.tcp_server",
    "simulator.test_client",
    "simulator.udp_emitter",
    "simulator.protocols",
    "simulator.protocols.base",
    "simulator.protocols.tcm873",
    "simulator.protocols.tcm863_binary",
    "simulator.protocols.tcm863_json",
    "simulator.gui",
    "simulator.gui.app",
    "simulator.gui.widgets",
    "simulator.gui.workers",
    "examples.anpr_consumer_example",
    "imageio_ffmpeg",
    "lap",
]
hiddenimports += collect_submodules("ultralytics")

pathex = [str(ROOT)] + [p for p in sys.path if p and os.path.isdir(p)]

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=pathex,
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "matplotlib",
        "tensorboard",
        "IPython",
        "jupyter",
        "paddle",
        "paddlepaddle",
        "insightface",
        "onnxruntime",
        "torchreid",
        "sahi",
        "fastapi",
        "uvicorn",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="rtsp-radar-simulator",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="rtsp-radar-simulator",
)
