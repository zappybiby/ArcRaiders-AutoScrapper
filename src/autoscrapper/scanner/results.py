from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, List, Optional, Tuple

if TYPE_CHECKING:
    from ..inventory.grid import Cell
    from ..rules.lookup import Decision


@dataclass
class ScanStats:
    """
    Aggregate metrics for the scan useful for reporting.
    """

    items_in_stash: Optional[int]
    stash_count_text: str
    pages_planned: int
    pages_scanned: int
    processing_seconds: float


@dataclass
class ItemActionResult:
    page: int
    cell: Cell
    item_name: str
    decision: Optional[Decision]
    action_taken: str
    raw_item_text: Optional[str] = None
    note: Optional[str] = None


_UNREADABLE_REASONS = {
    "UNREADABLE_NO_INFOBOX": "infobox missing",
    "UNREADABLE_NO_OCR": "ocr not run",
    "UNREADABLE_OCR_FAILED": "ocr failed",
    "UNREADABLE_TITLE": "title unreadable",
}

_SKIP_REASONS = {
    "SKIP_NO_NAME": "missing OCR name",
    "SKIP_NO_ACTION_MAP": "no action map loaded",
    "SKIP_UNLISTED": "no configured decision",
    "SKIP_NO_ACTION_BBOX": "action not found in item infobox",
    "SKIP_NO_INFOBOX": "infobox missing",
}


def _describe_action(action_taken: str) -> Tuple[str, List[str]]:
    """
    Normalize the action label (for display) and attach human-readable details.
    """
    details: List[str] = []
    if action_taken.startswith("SKIP_"):
        reason = _SKIP_REASONS.get(
            action_taken, action_taken.replace("SKIP_", "").replace("_", " ").lower()
        )
        details.append(reason)
        return "SKIP", details

    if action_taken.startswith("UNREADABLE_"):
        reason = _UNREADABLE_REASONS.get(
            action_taken,
            action_taken.replace("UNREADABLE_", "").replace("_", " ").lower(),
        )
        details.append(reason)
        return "UNREADABLE", details

    if action_taken.startswith("DRY_RUN_"):
        base = action_taken[len("DRY_RUN_") :]
        details.append("dry run")
        return f"DRY-{base}", details

    return action_taken, details


def _outcome_style(label: str) -> str:
    base = label.replace("DRY-", "")
    return {
        "KEEP": "green",
        "RECYCLE": "cyan",
        "SELL": "magenta",
        "UNREADABLE": "yellow",
        "SKIP": "red",
    }.get(base, "white")
