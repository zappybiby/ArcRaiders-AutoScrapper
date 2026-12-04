from __future__ import annotations

from typing import Tuple

GRID_COLS = 4  # 4 across
GRID_ROWS = 5  # 5 down

# Reference window size (the layout was captured at 1920x1080)
REF_WIDTH = 1920
REF_HEIGHT = 1080

# Inventory grid ROI normalized to the window (x, y, w, h)
# Ref @ 1920x1080: x=146, y=262, w=423, h=545
GRID_ROI_NORM = (0.0760, 0.2426, 0.2203, 0.5046)

# Mouse-safe ROI outside the grid to avoid occluding cells during detection
SAFE_MOUSE_RECT_NORM = (0.1646, 0.1370, 0.0411, 0.0509)

# Item title placement inside the infobox (relative to infobox size)
TITLE_HEIGHT_REL = 0.18

# Confirmation buttons (window-normalized rectangles)
SELL_CONFIRM_RECT_NORM = (0.5047, 0.6941, 0.1791, 0.0531)
RECYCLE_CONFIRM_RECT_NORM = (0.5058, 0.6274, 0.1777, 0.0544)

# Inventory count ROI (window-normalized rectangle)
# Matches the always-visible "items in stash" label near the top-left.
INVENTORY_COUNT_RECT_NORM = (
    171 / REF_WIDTH,
    173 / REF_HEIGHT,
    62 / REF_WIDTH,
    23 / REF_HEIGHT,
)


def normalized_rect_to_window(
    norm_rect: Tuple[float, float, float, float],
    window_width: int,
    window_height: int,
) -> Tuple[int, int, int, int]:
    """
    Scale a normalized rectangle (x, y, w, h in [0,1]) to window-relative pixels.
    """
    nx, ny, nw, nh = norm_rect
    x = int(round(nx * window_width))
    y = int(round(ny * window_height))
    w = max(1, int(round(nw * window_width)))
    h = max(1, int(round(nh * window_height)))
    return x, y, w, h


def inventory_roi_rect(
    window_width: int, window_height: int
) -> Tuple[int, int, int, int]:
    """
    Window-relative rectangle for the inventory grid ROI.
    """
    return normalized_rect_to_window(GRID_ROI_NORM, window_width, window_height)


def safe_mouse_point(window_width: int, window_height: int) -> Tuple[int, int]:
    """
    Window-relative point to park the mouse while detecting cells.
    """
    sx, sy, sw, sh = normalized_rect_to_window(
        SAFE_MOUSE_RECT_NORM, window_width, window_height
    )
    return sx + sw // 2, sy + sh // 2


def grid_center_point(window_width: int, window_height: int) -> Tuple[int, int]:
    """
    Window-relative center point of the grid ROI (useful for scrolling).
    """
    gx, gy, gw, gh = inventory_roi_rect(window_width, window_height)
    return gx + gw // 2, gy + gh // 2


# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------


def title_roi(infobox_rect: Tuple[int, int, int, int]) -> Tuple[int, int, int, int]:
    """
    Compute the ROI for the title text within the infobox.
    """
    x, y, w, h = infobox_rect
    title_h = int(TITLE_HEIGHT_REL * h)
    return x, y, w, max(1, title_h)


def rect_center(rect: Tuple[int, int, int, int]) -> Tuple[int, int]:
    """
    Center (cx, cy) of a rectangle.
    """
    x, y, w, h = rect
    return x + w // 2, y + h // 2


def window_relative_to_screen(
    rect: Tuple[int, int, int, int],
    window_left: int,
    window_top: int,
) -> Tuple[int, int, int, int]:
    """
    Convert a window-relative rectangle to absolute screen coordinates.
    """
    x, y, w, h = rect
    return window_left + x, window_top + y, w, h


def inventory_count_rect(
    window_width: int, window_height: int
) -> Tuple[int, int, int, int]:
    """
    Window-relative rectangle for the always-visible inventory count label.
    """
    return normalized_rect_to_window(
        INVENTORY_COUNT_RECT_NORM, window_width, window_height
    )


def sell_confirm_button_rect(
    window_left: int,
    window_top: int,
    window_width: int,
    window_height: int,
) -> Tuple[int, int, int, int]:
    """
    Absolute screen rectangle for the Sell confirmation button.
    """
    rel_rect = normalized_rect_to_window(
        SELL_CONFIRM_RECT_NORM, window_width, window_height
    )
    return window_relative_to_screen(rel_rect, window_left, window_top)


def recycle_confirm_button_rect(
    window_left: int,
    window_top: int,
    window_width: int,
    window_height: int,
) -> Tuple[int, int, int, int]:
    """
    Absolute screen rectangle for the Recycle confirmation button.
    """
    rel_rect = normalized_rect_to_window(
        RECYCLE_CONFIRM_RECT_NORM, window_width, window_height
    )
    return window_relative_to_screen(rel_rect, window_left, window_top)


def sell_confirm_button_center(
    window_left: int,
    window_top: int,
    window_width: int,
    window_height: int,
) -> Tuple[int, int]:
    """
    Center of the Sell confirmation button (absolute screen coords).
    """
    return rect_center(
        sell_confirm_button_rect(window_left, window_top, window_width, window_height)
    )


def recycle_confirm_button_center(
    window_left: int,
    window_top: int,
    window_width: int,
    window_height: int,
) -> Tuple[int, int]:
    """
    Center of the Recycle confirmation button (absolute screen coords).
    """
    return rect_center(
        recycle_confirm_button_rect(
            window_left, window_top, window_width, window_height
        )
    )
