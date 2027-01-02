"""Project command-line entry point for the worker and offline backtests."""

import sys

from backend.backtesting.cli import run_backtest_cli
from backend.live_trading.__main__ import main as live_worker_main


def main() -> None:
    """Run the supported live-worker commands (disabled by default)."""
    if "--backtest" in sys.argv:
        arguments = [argument for argument in sys.argv[1:] if argument != "--backtest"]
        raise SystemExit(run_backtest_cli(arguments))
    live_worker_main()


if __name__ == "__main__":
    main()
