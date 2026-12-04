from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from ..config import ScanSettings
from ..desktop.input import (
    ACTION_DELAY,
    MOVE_DURATION,
    abort_if_escape_pressed,
    click_window_relative,
    driver,
    move_absolute,
    pause_action,
    sleep_with_abort,
    timed_action,
)
from ..desktop.stop_key import DEFAULT_STOP_KEY
from ..inventory.grid import Cell
from ..desktop.window_capture import capture_region, get_active_target_window
from ..inventory.confirmation import confirmation_target
from ..inventory.infobox import find_infobox
from ..inventory.layout import rect_center
from ..inventory.ocr import InfoboxOcrResult, ocr_infobox, stash_totals
from ..rules.lookup import ActionMap, Decision

CELL_INFOBOX_LEFT_RIGHT_CLICK_GAP = 0.25
SELL_RECYCLE_SPEED_MULT = (
    1.5  # extra slack vs default pacing (MOVE_DURATION/ACTION_DELAY)
)

# Scrolling
# Pattern derivation (calibrator data):
# - dy_per_scroll_px ~= 31.961 at 1920x1080
# - row_height_px ~= 104.000, so rows_per_scroll ~= 0.3073
# - target move per page is 5 rows (520 px)
# The sequence below is the 20-step minimum-error pattern while allowing up to
# 10 px of undershoot (old-row overlap) and is used as a repeating cycle.
# Calibration at multiple resolutions was consistent with the same rows/scroll
# ratio, so this fixed pattern is used across resolutions.
SCROLL_CLICKS_PATTERN = (
    16,
    17,
    16,
    16,
    17,
    16,
    16,
    16,
    17,
    16,
    16,
    16,
    17,
    16,
    16,
    17,
    16,
    16,
    16,
    17,
)
SCROLL_MOVE_DURATION = 0.5
SCROLL_INTERVAL = 0.04
SCROLL_SETTLE_DELAY = 0.05

# Keep action fallback timings aligned with persisted scan settings.
_DEFAULT_SCAN_SETTINGS = ScanSettings()
INPUT_ACTION_DELAY = _DEFAULT_SCAN_SETTINGS.input_action_delay_ms / 1000.0
ITEM_INFOBOX_SETTLE_DELAY = _DEFAULT_SCAN_SETTINGS.item_infobox_settle_delay_ms / 1000.0
POST_SELL_RECYCLE_DELAY = _DEFAULT_SCAN_SETTINGS.post_sell_recycle_delay_ms / 1000.0


@dataclass(frozen=True)
class ActionExecutionContext:
    apply_actions: bool
    win_left: int
    win_top: int
    win_width: int
    win_height: int
    stop_key: str
    action_delay: float
    item_infobox_settle_delay: float
    post_action_delay: float


def _active_frame(context: ActionExecutionContext):
    if get_active_target_window() is None:
        raise RuntimeError("Scan stopped because ARC Raiders lost focus.")
    return capture_region(
        (context.win_left, context.win_top, context.win_width, context.win_height)
    )


def _apply_destructive_decision(
    *,
    decision: Decision,
    infobox_rect,
    infobox_ocr,
    action_bbox_rel,
    context: ActionExecutionContext,
) -> str:
    if infobox_rect is None or infobox_ocr is None:
        return "SKIP_NO_INFOBOX"
    if action_bbox_rel is None:
        return "SKIP_NO_ACTION_BBOX"
    if not context.apply_actions:
        return f"DRY_RUN_{decision}"

    frame = _active_frame(context)
    if find_infobox(frame) != infobox_rect:
        raise RuntimeError("Inventory menu moved before the action. Scan stopped.")
    x, y, w, h = infobox_rect
    current = ocr_infobox(frame[y : y + h, x : x + w])
    label = current.sell_bbox if decision == "SELL" else current.recycle_bbox
    if current.item_name != infobox_ocr.item_name or label is None:
        raise RuntimeError(
            "Inventory selection changed before the action. Scan stopped."
        )
    before = stash_totals(frame)
    if before is None:
        raise RuntimeError(
            "Could not read the stash before the transaction. Scan stopped."
        )
    bx, by = rect_center(label)
    pause = context.action_delay * SELL_RECYCLE_SPEED_MULT
    stop = context.stop_key
    click_window_relative(
        x + bx, y + by, context.win_left, context.win_top, pause=pause, stop_key=stop
    )
    sleep_with_abort(context.item_infobox_settle_delay, stop_key=stop)

    target = confirmation_target(_active_frame(context), decision, current.item_name)
    if target is None:
        raise RuntimeError(
            f"Could not verify the {decision.lower()} dialog for {current.item_name}. Scan stopped."
        )
    click_window_relative(
        *target, context.win_left, context.win_top, pause=pause, stop_key=stop
    )
    sleep_with_abort(context.post_action_delay, stop_key=stop)
    previous = None
    for _ in range(8):
        after = stash_totals(_active_frame(context))
        if after is not None and after != before and after == previous:
            if decision == "RECYCLE" or after[0] < before[0] or after[1] < before[1]:
                return decision
        previous = after
        sleep_with_abort(0.1, stop_key=stop)
    raise RuntimeError(
        f"Could not verify the stash changed after {decision.lower()}. Scan stopped."
    )


def resolve_action_taken(
    *,
    decision: Optional[Decision],
    item_name: str,
    actions: ActionMap,
    infobox_rect: Optional[Tuple[int, int, int, int]],
    infobox_ocr: Optional[InfoboxOcrResult],
    sell_bbox_rel: Optional[Tuple[int, int, int, int]],
    recycle_bbox_rel: Optional[Tuple[int, int, int, int]],
    context: ActionExecutionContext,
) -> str:
    if decision is None:
        if not item_name:
            if infobox_rect is None:
                return "UNREADABLE_NO_INFOBOX"
            if infobox_ocr is None:
                return "UNREADABLE_NO_OCR"
            if infobox_ocr.ocr_failed:
                return "UNREADABLE_OCR_FAILED"
            return "UNREADABLE_TITLE"
        if not actions:
            return "SKIP_NO_ACTION_MAP"
        return "SKIP_UNLISTED"

    if decision == "KEEP":
        return "KEEP"
    if decision == "SELL":
        return _apply_destructive_decision(
            decision=decision,
            infobox_rect=infobox_rect,
            infobox_ocr=infobox_ocr,
            action_bbox_rel=sell_bbox_rel,
            context=context,
        )
    if decision == "RECYCLE":
        return _apply_destructive_decision(
            decision=decision,
            infobox_rect=infobox_rect,
            infobox_ocr=infobox_ocr,
            action_bbox_rel=recycle_bbox_rel,
            context=context,
        )
    return "SCAN_ONLY"


def dismiss_open_menu(context: ActionExecutionContext) -> None:
    """Close the previous item's menu before a navigation click can hit a command."""
    rect = find_infobox(_active_frame(context))
    if rect is None:
        return
    x, y, w, h = rect
    # The gutter left of the stash categories has no inventory controls.
    px, py = max(1, context.win_width // 200), context.win_height // 2
    if x <= px < x + w and y <= py < y + h:
        raise RuntimeError("Inventory menu covers its dismissal point. Scan stopped.")
    click_window_relative(
        px,
        py,
        context.win_left,
        context.win_top,
        pause=context.action_delay,
        stop_key=context.stop_key,
    )
    if find_infobox(_active_frame(context)) is not None:
        raise RuntimeError("Inventory menu remained open. Scan stopped.")


def open_cell_item_infobox(
    cell: Cell,
    window_left: int,
    window_top: int,
    *,
    stop_key: str = DEFAULT_STOP_KEY,
    pause: float = ACTION_DELAY,
    move_duration: float = MOVE_DURATION,
    left_right_click_gap: float = CELL_INFOBOX_LEFT_RIGHT_CLICK_GAP,
) -> None:
    """
    Hover the cell, then left-click and right-click to open its item infobox.
    """
    abort_if_escape_pressed(stop_key)
    cx, cy = _cell_screen_center(cell, window_left, window_top)
    timed_action(driver.moveTo, cx, cy, duration=move_duration, stop_key=stop_key)
    pause_action(pause, stop_key=stop_key)
    timed_action(driver.leftClick, cx, cy, stop_key=stop_key)
    pause_action(left_right_click_gap, stop_key=stop_key)
    timed_action(driver.rightClick, cx, cy, stop_key=stop_key)
    pause_action(pause, stop_key=stop_key)


def scroll_to_next_grid_at(
    clicks: int,
    grid_center_abs: Tuple[int, int],
    safe_point_abs: Tuple[int, int],
    grid_region: Tuple[int, int, int, int],
    *,
    stop_key: str = DEFAULT_STOP_KEY,
    pause: float = ACTION_DELAY,
    move_duration: float = SCROLL_MOVE_DURATION,
    scroll_interval: float = SCROLL_INTERVAL,
    settle_delay: float = SCROLL_SETTLE_DELAY,
):
    """
    Scroll with the cursor positioned inside the grid to ensure the carousel moves.
    Optionally park the cursor back at a safe point afterwards.
    """
    abort_if_escape_pressed(stop_key)
    gx, gy = grid_center_abs
    scroll_clicks = -abs(clicks)

    # Match the working standalone script: slow move into position, click, then vertical scroll.
    timed_action(driver.moveTo, gx, gy, duration=move_duration, stop_key=stop_key)
    pause_action(pause, stop_key=stop_key)
    abort_if_escape_pressed(stop_key)
    timed_action(driver.leftClick, gx, gy, stop_key=stop_key)
    pause_action(pause, stop_key=stop_key)

    before = capture_region(grid_region)
    print(
        f"[scroll] vscroll clicks={scroll_clicks} interval={scroll_interval} at=({gx},{gy})",
        flush=True,
    )
    timed_action(
        driver.vscroll,
        clicks=scroll_clicks,
        interval=scroll_interval,
        stop_key=stop_key,
    )
    sleep_with_abort(settle_delay, stop_key=stop_key)

    sx, sy = safe_point_abs
    move_absolute(sx, sy, pause=pause, stop_key=stop_key)
    return before, capture_region(grid_region)


def _cell_screen_center(
    cell: Cell, window_left: int, window_top: int
) -> Tuple[int, int]:
    cx, cy = cell.safe_center
    return int(window_left + cx), int(window_top + cy)
