"""
Unified entrypoint for frozen Ubuntu and Windows executables.
- Launches the Desktop GUI by default (when started with no arguments).
- Dispatches to the CLI when passed subcommands (analyze, play, listen, view, gui).
"""

import multiprocessing
import sys


def main():
    multiprocessing.freeze_support()

    cli_commands = {"analyze", "play", "listen", "view", "gui", "--help", "-h"}
    if len(sys.argv) > 1 and sys.argv[1] in cli_commands:
        from simulator.cli import cli
        cli()
    else:
        from simulator.gui import launch_gui
        launch_gui()


if __name__ == "__main__":
    main()
