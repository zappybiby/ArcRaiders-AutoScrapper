"""Locate the inventory context menu in a captured game window."""

import cv2
import numpy as np

from .debug_images import save_debug_image


def menu_header(gray: np.ndarray) -> tuple[int, tuple[int, int, int, int]] | None:
    """Locate the first divider and the title ink above it in a grayscale menu."""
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
    # A menu has a thin rule with paper below it and one left-aligned title above.
    if divider < 8:
        return None
    below = gray[divider + max(2, divider // 8), inset:-inset]
    if (below < paper - 12).mean() > 0.12:
        return None
    margin = max(1, divider // 8)
    header = gray[margin:divider, margin:-margin]
    if not header.size:
        return None
    x, y, w, h = cv2.boundingRect((header < paper - 65).astype(np.uint8))
    x += margin
    y += margin
    if not (
        0.10 * divider <= x <= 0.5 * divider
        and 0.18 * divider <= h <= 0.52 * divider
        and y >= 0.15 * divider
        and y + h <= 0.85 * divider
    ):
        return None
    return divider, (x, y, w, h)


def find_infobox(frame: np.ndarray) -> tuple[int, int, int, int] | None:
    if frame.size == 0:
        return None
    height, width = frame.shape[:2]
    preview = cv2.cvtColor(frame[::2, ::2], cv2.COLOR_BGR2GRAY)
    _, mask = cv2.threshold(preview, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    save_debug_image("menu_mask", mask)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in sorted(contours, key=cv2.contourArea, reverse=True):
        x, y, w, h = cv2.boundingRect(contour)
        if w < 48 or h < 32:
            continue
        region = mask[y : y + h, x : x + w] > 0
        # The highlighted inventory slot can touch the panel along one side.
        cols = np.flatnonzero(region.mean(axis=0) > 0.65)
        if len(cols) < 48:
            continue
        rows = np.flatnonzero(region[:, cols].mean(axis=1) > 0.80)
        if not len(rows):
            continue
        left, right = int(2 * (x + cols[0])), min(width, int(2 * (x + cols[-1] + 1)))
        top, bottom = int(2 * (y + rows[0])), min(height, int(2 * (y + rows[-1] + 1)))
        gray = cv2.cvtColor(frame[top:bottom, left:right], cv2.COLOR_BGR2GRAY)
        if menu_header(gray) is not None:
            return left, top, right - left, bottom - top
    return None
