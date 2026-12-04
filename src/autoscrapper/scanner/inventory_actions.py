from __future__ import annotations

from dataclasses import dataclass, field
from math import ceil
from time import monotonic
from typing import Optional, Tuple

from ..config import ScanSettings
from ..desktop.input import (
    ACTION_DELAY,
    MOVE_DURATION,
    abort_if_escape_pressed,
    click_window_relative,
    driver,
    move_absolute,
    move_window_relative,
    pause_action,
    sleep_with_abort,
    timed_action,
)
from ..desktop.stop_key import DEFAULT_STOP_KEY
from ..inventory.grid import Cell, SlotReference
from ..desktop.window_capture import capture_region, require_active_scan_window
from ..inventory.confirmation import confirmation_target
from ..inventory.infobox import find_infobox, menu_row_is_hovered, visible_item_panels
from ..inventory.layout import rect_center
from ..inventory.ocr import InfoboxOcrResult, ocr_infobox, stash_totals
from ..rules.lookup import ActionMap, Decision

SELL_RECYCLE_SPEED_MULT = (
    1.5  # extra slack vs default pacing (MOVE_DURATION/ACTION_DELAY)
)

# Five stash rows take about 16.25 wheel notches. Starting at the top, use the
# extra notch every fourth page advance to keep the first unread row fully visible.
SCROLL_CLICKS_PATTERN = (16, 16, 16, 17)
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
    confirmation_positions: dict[Decision, tuple[int, int]] = field(
        default_factory=dict, init=False, compare=False, repr=False
    )


def capture_active_frame(context: ActionExecutionContext):
    require_active_scan_window()
    return capture_region(
        (context.win_left, context.win_top, context.win_width, context.win_height)
    )


def _transaction_frames(
    context: ActionExecutionContext,
    settle_delay: float,
    *,
    interval: float,
    attempts: int,
    elapsed: float = 0,
):
    # The game starts settling as soon as the click is sent. Use the overlap
    # between the input and settle pauses for extra reads on slower frames.
    input_pause = context.action_delay * SELL_RECYCLE_SPEED_MULT
    sleep_with_abort(
        max(0, max(input_pause, settle_delay) - elapsed), stop_key=context.stop_key
    )
    extra_reads = ceil(min(input_pause, settle_delay) / interval)
    for attempt in range(attempts + extra_reads):
        if attempt:
            sleep_with_abort(interval, stop_key=context.stop_key)
        yield capture_active_frame(context)


def _apply_destructive_decision(
    *,
    decision: Decision,
    infobox_rect,
    infobox_ocr,
    action_bbox_rel,
    selection: SlotReference,
    context: ActionExecutionContext,
) -> str:
    if infobox_rect is None or infobox_ocr is None:
        return "SKIP_NO_INFOBOX"
    if action_bbox_rel is None:
        return "SKIP_NO_ACTION_BBOX"
    sleep_with_abort(0.05, stop_key=context.stop_key)
    frame = capture_active_frame(context)
    if find_infobox(frame) != infobox_rect or not selection.is_highlighted(
        frame, infobox_rect
    ):
        raise RuntimeError(
            "The target slot or menu changed before the action. Scan stopped."
        )
    x, y, w, h = infobox_rect
    current = ocr_infobox(frame[y : y + h, x : x + w])
    label = current.sell_bbox if decision == "SELL" else current.recycle_bbox
    if current.item_name != infobox_ocr.item_name or label != action_bbox_rel:
        raise RuntimeError(
            "Inventory selection changed before the action. Scan stopped."
        )
    if not context.apply_actions:
        return f"DRY_RUN_{decision}"
    before = stash_totals(frame)
    if before is None:
        raise RuntimeError(
            "Could not read the stash before the transaction. Scan stopped."
        )
    _, by = rect_center(label)
    menu_point = x + w * 3 // 4, y + by
    stop = context.stop_key
    require_active_scan_window()
    move_window_relative(
        *menu_point, context.win_left, context.win_top, pause=0, stop_key=stop
    )
    for _ in range(8):
        hover = capture_active_frame(context)
        if find_infobox(hover) != infobox_rect or not selection.is_highlighted(
            hover, infobox_rect
        ):
            raise RuntimeError("The selected slot or menu changed before the click.")
        if menu_row_is_hovered(hover, infobox_rect, menu_point[1]):
            break
        sleep_with_abort(0.05, stop_key=stop)
    else:
        raise RuntimeError(
            f"The {decision.lower()} row did not highlight. Scan stopped."
        )
    require_active_scan_window()
    click_window_relative(
        *menu_point, context.win_left, context.win_top, pause=0, stop_key=stop
    )
    clicked_at = monotonic()
    predicted = context.confirmation_positions.get(decision)
    if predicted is not None:
        require_active_scan_window()
        move_window_relative(
            *predicted,
            context.win_left,
            context.win_top,
            pause=ACTION_DELAY,
            stop_key=stop,
        )
    for frame in _transaction_frames(
        context,
        context.item_infobox_settle_delay,
        interval=0.05,
        attempts=5,
        elapsed=monotonic() - clicked_at,
    ):
        target = confirmation_target(frame, decision, current.item_name)
        if target is not None:
            break
    else:
        raise RuntimeError(
            f"Could not verify the {decision.lower()} dialog for {current.item_name}. Scan stopped."
        )
    require_active_scan_window()
    context.confirmation_positions[decision] = target
    if predicted != target or driver.position() != (
        context.win_left + target[0],
        context.win_top + target[1],
    ):
        move_window_relative(
            *target,
            context.win_left,
            context.win_top,
            pause=ACTION_DELAY,
            stop_key=stop,
        )
    require_active_scan_window()
    click_window_relative(
        *target, context.win_left, context.win_top, pause=0, stop_key=stop
    )
    previous = None
    for frame in _transaction_frames(
        context, context.post_action_delay, interval=0.1, attempts=8
    ):
        after = stash_totals(frame)
        if after is not None and after != before and after == previous:
            if decision == "RECYCLE" or after[0] < before[0] or after[1] < before[1]:
                return decision
        previous = after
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
    selection: SlotReference,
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
            selection=selection,
            context=context,
        )
    if decision == "RECYCLE":
        return _apply_destructive_decision(
            decision=decision,
            infobox_rect=infobox_rect,
            infobox_ocr=infobox_ocr,
            action_bbox_rel=recycle_bbox_rel,
            selection=selection,
            context=context,
        )
    return "SCAN_ONLY"


def dismiss_open_menu(context: ActionExecutionContext):
    """Click the empty stash gutter and return the verified neutral frame."""
    px, py = max(1, context.win_width // 200), context.win_height // 2
    if any(
        x <= px < x + w and y <= py < y + h
        for x, y, w, h in visible_item_panels(capture_active_frame(context))
    ):
        raise RuntimeError("Inventory menu covers its dismissal point. Scan stopped.")
    require_active_scan_window()
    click_window_relative(
        px,
        py,
        context.win_left,
        context.win_top,
        pause=context.action_delay,
        stop_key=context.stop_key,
    )
    for attempt in range(3):
        if attempt:
            sleep_with_abort(0.05, stop_key=context.stop_key)
        frame = capture_active_frame(context)
        if not visible_item_panels(frame):
            return frame
    raise RuntimeError("Inventory menu remained open. Scan stopped.")


def open_cell_item_infobox(
    cell: Cell,
    window_left: int,
    window_top: int,
    *,
    stop_key: str = DEFAULT_STOP_KEY,
    hover_delay: float = ScanSettings.cell_hover_delay_ms / 1000,
    move_duration: float = MOVE_DURATION,
) -> None:
    """
    Let the pointer settle on the cell, then open its action menu.
    """
    abort_if_escape_pressed(stop_key)
    cx, cy = _cell_screen_center(cell, window_left, window_top)
    require_active_scan_window()
    timed_action(driver.moveTo, cx, cy, duration=move_duration, stop_key=stop_key)
    pause_action(hover_delay, stop_key=stop_key)
    require_active_scan_window()
    timed_action(driver.rightClick, cx, cy, stop_key=stop_key)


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
