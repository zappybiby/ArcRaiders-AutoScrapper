from __future__ import annotations

import argparse
import sys


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="autoscrapper scan",
        description="Open the Textual scan interface directly.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Scan only; log planned actions without clicking sell/recycle.",
    )
    return parser


def _run_tui() -> int:
    from .tui import run_tui

    return run_tui()


def _print_usage() -> None:
    print("Usage: autoscrapper")
    print("       autoscrapper scan [--dry-run]")
    print()
    print("Running without arguments starts the Textual UI.")
    print("'scan' opens the Textual scan screen directly.")


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        return _run_tui()

    cmd, *rest = args
    cmd = cmd.lower().strip()

    if cmd in {"-h", "--help", "help"}:
        _print_usage()
        return 0

    if cmd == "scan":
        args = _build_parser().parse_args(rest)
        from .tui import run_tui

        return run_tui(start_screen="scan", dry_run=args.dry_run)

    print(f"Unknown command: {cmd}\n")
    _print_usage()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
