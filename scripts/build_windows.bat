@echo off
setlocal enabledelayedexpansion

set ROOT_DIR=%~dp0..
cd /d "%ROOT_DIR%"

if not exist ".venv\Scripts\python.exe" (
    echo ==> Creating Windows virtual environment...
    python -m venv .venv
)

set PYTHON_BIN=.venv\Scripts\python.exe

echo ==> Installing runtime and build dependencies...
%PYTHON_BIN% -m pip install --upgrade pip
%PYTHON_BIN% -m pip install -r requirements.txt pyinstaller

if not exist "bin\mediamtx.exe" (
    echo ==> Downloading MediaMTX v1.21.3 for Windows...
    mkdir bin 2>nul
    %PYTHON_BIN% -c "from simulator.resources import resolve_mediamtx_binary; import shutil; p = resolve_mediamtx_binary(); shutil.copy2(p, 'bin/mediamtx.exe')"
)

if not exist "models\yolo11n.pt" (
    echo ==> Downloading YOLO11n model weights...
    mkdir models 2>nul
    %PYTHON_BIN% -c "from ultralytics import YOLO; m = YOLO('yolo11n.pt'); import shutil; shutil.move('yolo11n.pt', 'models/yolo11n.pt')"
)

echo ==> Building standalone Windows executable bundle...
%PYTHON_BIN% -m PyInstaller --noconfirm --clean packaging\rtsp_radar_simulator.spec

if exist "sample.mp4" (
    copy /Y sample.mp4 dist\rtsp-radar-simulator\sample.mp4 >nul
)

echo ==> Creating distributable ZIP archive...
powershell -NoProfile -Command "Compress-Archive -Path 'dist\rtsp-radar-simulator' -DestinationPath 'dist\rtsp-radar-simulator-windows-x86_64.zip' -Force"

echo.
echo Build complete!
echo   Executable : dist\rtsp-radar-simulator\rtsp-radar-simulator.exe
echo   Archive    : dist\rtsp-radar-simulator-windows-x86_64.zip
endlocal
