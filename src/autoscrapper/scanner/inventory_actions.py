from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from ..config import ScanSettings
from ..desktop.input import (
    ACTION_DELAY,
    MOVE_DURATION,
    abort_if_escape_pressed,
    click_absolute,
    click_window_relative,
    driver,
    move_absolute,
    move_window_relative,
    pause_action,
    sleep_with_abort,
    timed_action,
)
from ..desktop.stop_key import DEFAULT_STOP_KEY
from ..inventory.grid import Cell
from ..inventory.layout import (
    recycle_confirm_button_center,
    rect_center,
    sell_confirm_button_center,
)
from ..inventory.ocr import InfoboxOcrResult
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


def _perform_sell(
    infobox_rect: Tuple[int, int, int, int],
    action_bbox_rel: Tuple[int, int, int, int],
    window_left: int,
    window_top: int,
    window_width: int,
    window_height: int,
    *,
    stop_key: str = DEFAULT_STOP_KEY,
    action_delay: float = INPUT_ACTION_DELAY,
    item_infobox_settle_delay: float = ITEM_INFOBOX_SETTLE_DELAY,
    post_action_delay: float = POST_SELL_RECYCLE_DELAY,
) -> None:
    move_duration = MOVE_DURATION * SELL_RECYCLE_SPEED_MULT
    action_pause = action_delay * SELL_RECYCLE_SPEED_MULT
    bx, by, bw, bh = action_bbox_rel
    sell_bbox_win = (infobox_rect[0] + bx, infobox_rect[1] + by, bw, bh)
    sx, sy = rect_center(sell_bbox_win)
    move_window_relative(
        sx,
        sy,
        window_left,
        window_top,
        duration=move_duration,
        pause=action_pause,
        stop_key=stop_key,
    )
    click_window_relative(
        sx,
        sy,
        window_left,
        window_top,
        pause=action_pause,
        stop_key=stop_key,
    )
    sleep_with_abort(item_infobox_settle_delay, stop_key=stop_key)

    cx, cy = sell_confirm_button_center(
        window_left, window_top, window_width, window_height
    )
    move_absolute(
        cx,
        cy,
        duration=move_duration,
        pause=action_pause,
        stop_key=stop_key,
    )
    click_absolute(cx, cy, pause=action_pause, stop_key=stop_key)
    sleep_with_abort(post_action_delay, stop_key=stop_key)


def _apply_destructive_decision(
    *,
    decision: Decision,
    infobox_rect: Optional[Tuple[int, int, int, int]],
    infobox_ocr: Optional[InfoboxOcrResult],
    action_bbox_rel: Optional[Tuple[int, int, int, int]],
    context: ActionExecutionContext,
) -> str:
    if infobox_rect is None or infobox_ocr is None:
        return "SKIP_NO_INFOBOX"
    if action_bbox_rel is None:
        return "SKIP_NO_ACTION_BBOX"
    if not context.apply_actions:
        return f"DRY_RUN_{decision}"

    if decision == "SELL":
        _perform_sell(
            infobox_rect,
            action_bbox_rel,
            context.win_left,
            context.win_top,
            context.win_width,
            context.win_height,
            stop_key=context.stop_key,
            action_delay=context.action_delay,
            item_infobox_settle_delay=context.item_infobox_settle_delay,
            post_action_delay=context.post_action_delay,
        )
        return "SELL"

    _perform_recycle(
        infobox_rect,
        action_bbox_rel,
        context.win_left,
        context.win_top,
        context.win_width,
        context.win_height,
        stop_key=context.stop_key,
        action_delay=context.action_delay,
        item_infobox_settle_delay=context.item_infobox_settle_delay,
        post_action_delay=context.post_action_delay,
    )
    return "RECYCLE"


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


def _perform_recycle(
    infobox_rect: Tuple[int, int, int, int],
    action_bbox_rel: Tuple[int, int, int, int],
    window_left: int,
    window_top: int,
    window_width: int,
    window_height: int,
    *,
    stop_key: str = DEFAULT_STOP_KEY,
    action_delay: float = INPUT_ACTION_DELAY,
    item_infobox_settle_delay: float = ITEM_INFOBOX_SETTLE_DELAY,
    post_action_delay: float = POST_SELL_RECYCLE_DELAY,
) -> None:
    move_duration = MOVE_DURATION * SELL_RECYCLE_SPEED_MULT
    action_pause = action_delay * SELL_RECYCLE_SPEED_MULT
    bx, by, bw, bh = action_bbox_rel
    recycle_bbox_win = (infobox_rect[0] + bx, infobox_rect[1] + by, bw, bh)
    rx, ry = rect_center(recycle_bbox_win)
    move_window_relative(
        rx,
        ry,
        window_left,
        window_top,
        duration=move_duration,
        pause=action_pause,
        stop_key=stop_key,
    )
    click_window_relative(
        rx,
        ry,
        window_left,
        window_top,
        pause=action_pause,
        stop_key=stop_key,
    )
    sleep_with_abort(item_infobox_settle_delay, stop_key=stop_key)

    cx, cy = recycle_confirm_button_center(
        window_left, window_top, window_width, window_height
    )
    move_absolute(
        cx,
        cy,
        duration=move_duration,
        pause=action_pause,
        stop_key=stop_key,
    )
    click_absolute(cx, cy, pause=action_pause, stop_key=stop_key)
    sleep_with_abort(post_action_delay, stop_key=stop_key)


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
    safe_point_abs: Optional[Tuple[int, int]] = None,
    *,
    stop_key: str = DEFAULT_STOP_KEY,
    pause: float = ACTION_DELAY,
    move_duration: float = SCROLL_MOVE_DURATION,
    scroll_interval: float = SCROLL_INTERVAL,
    settle_delay: float = SCROLL_SETTLE_DELAY,
) -> None:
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

    if safe_point_abs is not None:
        sx, sy = safe_point_abs
        move_absolute(sx, sy, pause=pause, stop_key=stop_key)


def _cell_screen_center(
    cell: Cell, window_left: int, window_top: int
) -> Tuple[int, int]:
    cx, cy = cell.safe_center
    return int(window_left + cx), int(window_top + cy)
