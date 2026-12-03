#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PYTHON_BIN="${PYTHON_BIN:-$ROOT_DIR/.venv/bin/python}"
if [ ! -x "$PYTHON_BIN" ]; then
  echo "Error: Python virtualenv not found at $PYTHON_BIN"
  exit 1
fi

echo "==> Checking build dependencies (pyinstaller, imageio-ffmpeg)..."
"$PYTHON_BIN" -m pip install --quiet pyinstaller imageio-ffmpeg

# Ensure Linux MediaMTX binary exists in bin/
if [ ! -f "$ROOT_DIR/bin/mediamtx" ]; then
  echo "==> Downloading MediaMTX v1.21.3 for Linux..."
  "$PYTHON_BIN" -c "from simulator.resources import resolve_mediamtx_binary; import shutil; p = resolve_mediamtx_binary(); shutil.copy2(p, 'bin/mediamtx')"
  chmod +x "$ROOT_DIR/bin/mediamtx"
fi

echo "==> Building standalone Ubuntu executable bundle..."
"$PYTHON_BIN" -m PyInstaller --noconfirm --clean "$ROOT_DIR/packaging/rtsp_radar_simulator.spec"

DIST_DIR="$ROOT_DIR/dist/rtsp-radar-simulator"
if [ -f "$ROOT_DIR/sample.mp4" ] && [ ! -f "$DIST_DIR/sample.mp4" ]; then
  cp "$ROOT_DIR/sample.mp4" "$DIST_DIR/sample.mp4"
fi

# Ensure NVIDIA/cuDNN shared libs in _internal/nvidia/*/lib are discoverable via _internal/
"$PYTHON_BIN" -c "
from pathlib import Path
internal = Path('$DIST_DIR/_internal')
for so in internal.glob('nvidia/*/lib/*.so*'):
    target = internal / so.name
    if not target.exists():
        target.symlink_to(so.relative_to(internal))
"

ARCHIVE_PATH="$ROOT_DIR/dist/rtsp-radar-simulator-ubuntu-x86_64.tar.gz"
echo "==> Creating distributable archive: $ARCHIVE_PATH"
tar -C "$ROOT_DIR/dist" -czf "$ARCHIVE_PATH" rtsp-radar-simulator

echo ""
echo "Build complete!"
echo "  Executable : $DIST_DIR/rtsp-radar-simulator"
echo "  Archive    : $ARCHIVE_PATH"
