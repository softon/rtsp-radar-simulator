"""
Unified entrypoint for frozen Ubuntu and Windows executables.
- Launches the Desktop GUI by default (when started with no arguments).
- Dispatches to the CLI when passed subcommands (analyze, play, listen, view, gui).
"""

import multiprocessing
import os
import sys
from pathlib import Path


def _setup_frozen_dll_paths():
    """Ensure bundled NVIDIA/CUDA/Qt DLL directories are searchable when frozen."""
    if not getattr(sys, "frozen", False) or not hasattr(sys, "_MEIPASS"):
        return
    meipass = Path(sys._MEIPASS)
    if os.name == "nt" and hasattr(os, "add_dll_directory"):
        for lib_dir in meipass.glob("nvidia/*/bin"):
            if lib_dir.is_dir():
                os.add_dll_directory(str(lib_dir))
        for lib_dir in meipass.glob("nvidia/*/lib"):
            if lib_dir.is_dir():
                os.add_dll_directory(str(lib_dir))


def main():
    multiprocessing.freeze_support()
    _setup_frozen_dll_paths()

    cli_commands = {"analyze", "play", "listen", "view", "gui", "--help", "-h"}
    if len(sys.argv) > 1 and sys.argv[1] in cli_commands:
        from simulator.cli import cli
        cli()
    else:
        from simulator.gui import launch_gui
        launch_gui()


if __name__ == "__main__":
    main()
