"""Locate the inventory context menu in a captured game window."""

import cv2
import numpy as np

from .debug_images import save_debug_image


def has_menu_header(panel: np.ndarray) -> bool:
    """Look for the full-width divider below the single-line item name."""
    height, width = panel.shape[:2]
    if width < 50 or height < width * 0.35:
        return False
    strip = panel[int(width * 0.15) : int(width * 0.21), width // 12 : -width // 12]
    gray = cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY).astype(np.int16)
    # The divider is darker than the menu background immediately above it.
    gap = max(1, round(width / 100))
    return bool(np.any(((gray[:-gap] - gray[gap:]) > 12).mean(axis=1) > 0.88))


def find_infobox(frame: np.ndarray) -> tuple[int, int, int, int] | None:
    if frame.size == 0:
        return None
    height, width = frame.shape[:2]
    scale = min(width / 1920, height / 1080)

    def kernel(w, h):
        return np.ones((max(1, round(h * scale)), max(1, round(w * scale))), np.uint8)

    mask = cv2.inRange(frame[::2, ::2], (185, 205, 220), (255, 255, 255))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel(11, 1))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel(78, 1))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel(1, 11))
    save_debug_image("menu_mask", mask)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in sorted(contours, key=cv2.contourArea, reverse=True):
        x, y, w, h = cv2.boundingRect(contour)
        if w < 90 * scale or h < 52 * scale:
            continue
        region = mask[y : y + h, x : x + w] > 0
        # The highlighted inventory slot can touch the panel along one side.
        cols = np.flatnonzero(region.mean(axis=0) > 0.65)
        if len(cols) < 90 * scale:
            continue
        rows = np.flatnonzero(region[:, cols].mean(axis=1) > 0.80)
        if not len(rows):
            continue
        left, right = int(2 * (x + cols[0])), min(width, int(2 * (x + cols[-1] + 1)))
        top, bottom = int(2 * (y + rows[0])), min(height, int(2 * (y + rows[-1] + 1)))
        if not 190 * scale <= right - left <= 320 * scale:
            continue
        if has_menu_header(frame[top:bottom, left:right]):
            return left, top, right - left, bottom - top
    return None
