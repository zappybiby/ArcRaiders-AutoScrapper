from __future__ import annotations

__all__ = ["run_tui"]


def run_tui(*, start_screen: str = "home", dry_run: bool = False) -> int:
    from . import app

    return app.run_tui(start_screen=start_screen, dry_run=dry_run)
