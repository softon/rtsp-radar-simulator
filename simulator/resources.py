"""
Cross-platform resource, binary, and writable-path resolution.
Supports running both from source and from frozen PyInstaller bundles (Ubuntu & Windows).
"""

import os
import platform
import shutil
import stat
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Optional

MEDIAMTX_VERSION = "1.21.3"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def get_bundle_dir() -> Path:
    """Return the root directory containing bundled read-only assets."""
    if is_frozen() and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def get_exe_dir() -> Path:
    """Return directory containing the executable (or repo root when running from source)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def resolve_resource_path(relative_path: str) -> Path:
    """
    Resolve a resource path across:
    1. Exact path / current working directory
    2. Executable directory (next to the binary)
    3. PyInstaller bundle directory (sys._MEIPASS) / repo root
    """
    p = Path(relative_path)
    if p.is_absolute() or p.exists():
        return p

    exe_candidate = get_exe_dir() / relative_path
    if exe_candidate.exists():
        return exe_candidate

    bundle_candidate = get_bundle_dir() / relative_path
    if bundle_candidate.exists():
        return bundle_candidate

    return p


def get_writable_data_dir() -> Path:
    """Return a writable directory for saving generated tracks JSON files."""
    cwd_data = Path.cwd() / "data"
    try:
        cwd_data.mkdir(parents=True, exist_ok=True)
        probe = cwd_data / ".write_test"
        probe.touch()
        probe.unlink()
        return cwd_data
    except OSError:
        fallback = Path.home() / ".rtsp-radar-simulator" / "data"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def resolve_ffmpeg_binary() -> str:
    """
    Locate FFmpeg binary in priority order:
    1. Bundled bin/ffmpeg(.exe)
    2. imageio-ffmpeg static binary (bundled inside wheel / PyInstaller)
    3. System PATH
    """
    exe_name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    for candidate in (
        get_exe_dir() / "bin" / exe_name,
        get_bundle_dir() / "bin" / exe_name,
    ):
        if candidate.exists():
            return str(candidate)

    try:
        import imageio_ffmpeg
        ff_exe = imageio_ffmpeg.get_ffmpeg_exe()
        if ff_exe and Path(ff_exe).exists():
            return ff_exe
    except Exception:
        pass

    which_ff = shutil.which("ffmpeg")
    if which_ff:
        return which_ff

    raise FileNotFoundError(
        "FFmpeg executable not found. Install imageio-ffmpeg or add ffmpeg to PATH."
    )


def get_mediamtx_download_url(version: str = MEDIAMTX_VERSION) -> Optional[str]:
    system = platform.system().lower()
    machine = platform.machine().lower()

    if machine in ("x86_64", "amd64"):
        arch = "amd64"
    elif machine in ("aarch64", "arm64"):
        arch = "arm64"
    else:
        arch = "amd64"

    if system == "linux":
        return f"https://github.com/bluenviron/mediamtx/releases/download/v{version}/mediamtx_v{version}_linux_{arch}.tar.gz"
    if system == "windows":
        return f"https://github.com/bluenviron/mediamtx/releases/download/v{version}/mediamtx_v{version}_windows_{arch}.zip"
    if system == "darwin":
        return f"https://github.com/bluenviron/mediamtx/releases/download/v{version}/mediamtx_v{version}_darwin_{arch}.tar.gz"
    return None


def resolve_mediamtx_binary(custom_path: Optional[str] = None) -> Path:
    """
    Locate MediaMTX binary for the current OS (mediamtx on Linux, mediamtx.exe on Windows).
    Checks explicit path, bundle dir, exe dir, PATH, and user cache (downloading if needed).
    """
    bin_name = "mediamtx.exe" if os.name == "nt" else "mediamtx"

    candidates = []
    if custom_path:
        p = Path(custom_path)
        candidates.append(p)
        if os.name == "nt" and p.suffix.lower() != ".exe":
            candidates.append(p.with_suffix(".exe"))

    candidates.extend([
        Path("bin") / bin_name,
        get_exe_dir() / "bin" / bin_name,
        get_bundle_dir() / "bin" / bin_name,
    ])

    for cand in candidates:
        if cand.exists() and cand.is_file():
            if os.name != "nt" and not os.access(cand, os.X_OK):
                cand.chmod(cand.stat().st_mode | stat.S_IEXEC)
            return cand.resolve()

    which_mtx = shutil.which("mediamtx")
    if which_mtx:
        return Path(which_mtx)

    # Fallback cache download if running from source without bin/mediamtx(.exe)
    cache_dir = Path.home() / ".cache" / "rtsp-radar-simulator" / "bin"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached_bin = cache_dir / bin_name
    if cached_bin.exists():
        return cached_bin

    url = get_mediamtx_download_url()
    if not url:
        raise FileNotFoundError(f"MediaMTX binary not found for {platform.system()} {platform.machine()}")

    archive = cache_dir / "mediamtx_download"
    try:
        urllib.request.urlretrieve(url, archive)
        if url.endswith(".tar.gz"):
            with tarfile.open(archive, "r:gz") as tar:
                tar.extract(bin_name, path=cache_dir)
        elif url.endswith(".zip"):
            with zipfile.ZipFile(archive, "r") as zf:
                zf.extract(bin_name, path=cache_dir)
        if os.name != "nt":
            cached_bin.chmod(cached_bin.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    finally:
        if archive.exists():
            archive.unlink()

    return cached_bin
