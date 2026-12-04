"""Locate the inventory context menu in a captured game window."""

import cv2
import numpy as np

from .debug_images import save_debug_image
from .layout import stash_ui_scale

_MIN_PREVIEW_WIDTH = 48


def menu_header(gray: np.ndarray) -> tuple[int, list[tuple[int, int, int, int]]] | None:
    """Measure the single-line header height and locate each printed title line."""
    height, width = gray.shape
    inset = max(1, width // 16)
    strip = gray[2 : height // 2, inset:-inset]
    if not strip.size:
        return None
    paper = float(np.median(strip[0]))
    dividers = np.flatnonzero((strip < paper - 12).mean(axis=1) > 0.88)
    if not dividers.size:
        return None
    divider = int(dividers[0]) + 2
    # A menu has a thin rule with paper below it and a left-aligned title above.
    if divider < 8:
        return None
    below = gray[divider + max(2, divider // 8), inset:-inset]
    if (below < paper - 12).mean() > 0.12:
        return None
    margin = max(1, divider // 8)
    ink = (gray[margin:divider, margin:-margin] < paper - 65).astype(np.uint8)
    rows = np.flatnonzero(ink.any(axis=1))
    if not len(rows):
        return None
    groups = np.split(rows, np.flatnonzero(np.diff(rows) > 1) + 1)
    if len(groups) > 2:
        return None
    line_height = divider - int(groups[-1][0] - groups[0][0])
    lines = []
    for group in groups:
        start = int(group[0])
        x, _, w, h = cv2.boundingRect(ink[start : group[-1] + 1])
        x += margin
        if not (
            0.10 * line_height <= x <= 0.5 * line_height
            and 0.18 * line_height <= h <= 0.52 * line_height
        ):
            return None
        lines.append((x, start + margin, w, h))
    if (
        lines[0][1] < 0.15 * line_height
        or divider - (rows[-1] + margin + 1) < 0.15 * line_height
    ):
        return None
    return line_height, lines


def _panel_columns(region: np.ndarray) -> np.ndarray:
    """Trim detached grid edges while keeping gaps within the panel artwork."""
    cols = np.flatnonzero(region.mean(axis=0) > 0.65)
    start, stop = 0, len(cols)
    for cut in np.flatnonzero(np.diff(cols) > 1) + 1:
        gap = cols[cut] - cols[cut - 1] - 1
        # A grid edge can join the menu contour but contribute very few columns.
        edge_limit = min(gap, _MIN_PREVIEW_WIDTH)
        if cut < edge_limit:
            start = cut
        elif len(cols) - cut < edge_limit:
            stop = cut
            break
    return cols[start:stop]


def _panel_rects(frame: np.ndarray):
    if frame.size == 0:
        return
    height, width = frame.shape[:2]
    # Sampling after conversion avoids packing a strided three-channel image.
    preview = np.ascontiguousarray(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)[::2, ::2])
    _, mask = cv2.threshold(preview, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    save_debug_image("menu_mask", mask)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in sorted(contours, key=cv2.contourArea, reverse=True):
        x, y, w, h = cv2.boundingRect(contour)
        if w < _MIN_PREVIEW_WIDTH or h < 32:
            continue
        region = mask[y : y + h, x : x + w] > 0
        # The highlighted inventory slot can touch the panel along one side.
        cols = _panel_columns(region)
        if len(cols) < _MIN_PREVIEW_WIDTH:
            continue
        rows = np.flatnonzero(region[:, cols].mean(axis=1) > 0.80)
        if not len(rows):
            continue
        left, right = int(2 * (x + cols[0])), min(width, int(2 * (x + cols[-1] + 1)))
        top, bottom = int(2 * (y + rows[0])), min(height, int(2 * (y + rows[-1] + 1)))
        yield left, top, right - left, bottom - top


def visible_item_panels(frame: np.ndarray):
    """Include open cards whose title cannot be read when checking for dismissal."""
    height, width = frame.shape[:2]
    scale = stash_ui_scale(width, height)
    return [
        r for r in _panel_rects(frame) if r[2] >= 140 * scale and r[3] >= 95 * scale
    ]


def find_infobox(frame: np.ndarray) -> tuple[int, int, int, int] | None:
    for left, top, w, h in _panel_rects(frame):
        gray = cv2.cvtColor(frame[top : top + h, left : left + w], cv2.COLOR_BGR2GRAY)
        if menu_header(gray) is not None:
            return left, top, w, h
    return None


def menu_row_is_hovered(
    frame: np.ndarray, menu: tuple[int, int, int, int], row_y: int
) -> bool:
    """Check the game's yellow hover highlight in the verified command row."""
    x, y, width, height = menu
    if not y < row_y < y + height - 1:
        return False
    strip = frame[row_y - 1 : row_y + 2, x + width * 2 // 3 : x + width * 4 // 5]
    if not strip.size:
        return False
    yellow = cv2.inRange(strip, (0, 120, 195), (115, 245, 255))
    return cv2.countNonZero(yellow) > yellow.size / 2
