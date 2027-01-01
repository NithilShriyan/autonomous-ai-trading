"""Project command-line entry point for the Angel One worker."""

from backend.live_trading.__main__ import main as live_worker_main


def main() -> None:
    """Run the supported live-worker commands (disabled by default)."""
    live_worker_main()


if __name__ == "__main__":
    main()
