from __future__ import annotations

import re
import time
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Optional, Tuple

import cv2
import numpy as np

from .debug_images import save_debug_image
from .tesseract import read_single_line
from .infobox import has_menu_header
from .layout import inventory_count_rect

TITLE_CHARACTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789().- '"


@dataclass
class InfoboxOcrResult:
    item_name: str
    raw_item_text: str
    sell_bbox: Optional[Tuple[int, int, int, int]]
    recycle_bbox: Optional[Tuple[int, int, int, int]]
    processed: np.ndarray
    preprocess_time: float
    ocr_time: float
    ocr_failed: bool = False


def menu_title(panel: np.ndarray) -> str:
    width = panel.shape[1]
    scale = width / 250
    top, bottom, margin = (max(1, round(n * scale)) for n in (6, 36, 7))
    header = panel[top:bottom, margin:-margin]
    if header.size == 0:
        return ""
    gray = cv2.cvtColor(header, cv2.COLOR_BGR2GRAY)
    x, y, w, h = cv2.boundingRect((gray < 175).astype(np.uint8))
    if not w or not h:
        return ""
    ink = gray[y : y + h, x : x + w]
    enlarged = cv2.resize(
        ink, None, fx=2 / scale, fy=2 / scale, interpolation=cv2.INTER_CUBIC
    )
    binary = cv2.threshold(enlarged, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    padded = cv2.copyMakeBorder(binary, 8, 8, 8, 8, cv2.BORDER_CONSTANT, value=255)
    save_debug_image("menu_title", padded)
    return read_single_line(padded, TITLE_CHARACTERS)


@cache
def _action_template(action: str) -> np.ndarray:
    path = Path(__file__).with_name("templates") / f"{action}.png"
    # imdecode also supports Windows installations with Unicode in the path.
    template = cv2.imdecode(
        np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE
    )
    if template is None:
        raise RuntimeError(f"Could not decode menu template {path}")
    return template


def _action_bounds(gray: np.ndarray, action: str) -> tuple[int, int, int, int] | None:
    height, width = gray.shape
    scale = width / 250
    template = cv2.resize(_action_template(action), None, fx=scale, fy=scale)
    left_half = gray[height // 2 :, : round(width * 0.4)]
    h, w = template.shape
    if h > left_half.shape[0] or w > left_half.shape[1]:
        return None
    scores = cv2.matchTemplate(left_half, template, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if score < 0.88:
        return None
    return x, height // 2 + y, w, h


def ocr_infobox(infobox_bgr: np.ndarray) -> InfoboxOcrResult:
    start = time.perf_counter()
    gray = cv2.cvtColor(infobox_bgr, cv2.COLOR_BGR2GRAY)
    if not has_menu_header(infobox_bgr):
        return InfoboxOcrResult(
            "", "", None, None, gray, time.perf_counter() - start, 0
        )
    sell = _action_bounds(gray, "sell")
    recycle = _action_bounds(gray, "recycle")
    preprocess_time = time.perf_counter() - start
    start = time.perf_counter()
    title = menu_title(infobox_bgr)
    return InfoboxOcrResult(
        title, title, sell, recycle, gray, preprocess_time, time.perf_counter() - start
    )


def ocr_inventory_count(roi_bgr: np.ndarray) -> Tuple[Optional[int], str]:
    """
    OCR the "items in stash" label and return (count, raw_text).
    """
    if roi_bgr.size == 0:
        return None, ""

    save_debug_image("inventory_count_raw", roi_bgr)
    # Full stashes use red digits. Filtered categories show only the used count,
    # followed by a separate currency icon.
    red = roi_bgr[:, :, 2]
    columns = np.flatnonzero((red > 125).any(axis=0))
    if not len(columns):
        return None, ""
    gap = max(2, round(red.shape[0] * 0.22))
    group = np.split(columns, np.flatnonzero(np.diff(columns) > gap) + 1)[0]
    digits = 255 - red[:, group[0] : group[-1] + 1]
    padded = cv2.copyMakeBorder(digits, 2, 2, 4, 4, cv2.BORDER_CONSTANT, value=255)
    processed = cv2.resize(padded, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    save_debug_image("inventory_count_processed", processed)
    raw = read_single_line(processed, "0123456789/")
    match = re.fullmatch(r"([0-9]+)(?:/[0-9]+)?", raw)
    return (int(match[1]) if match else None), raw


def stash_totals(frame: np.ndarray) -> tuple[int, int] | None:
    """Read occupied slots and stash value to verify a completed transaction."""
    height, width = frame.shape[:2]
    x, y, w, h = inventory_count_rect(width, height)
    count, _ = ocr_inventory_count(frame[y : y + h, x : x + w])
    if count is None:
        return None
    red = frame[y : y + h, x : x + round(w * 3.4), 2]
    columns = np.flatnonzero((red > 125).any(axis=0))
    groups = np.split(
        columns, np.flatnonzero(np.diff(columns) > max(2, round(h * 0.22))) + 1
    )
    if len(groups) != 3:  # count, currency icon, value
        return None
    amount = 255 - red[:, groups[2][0] - 2 : groups[2][-1] + 4]
    raw = read_single_line(cv2.resize(amount, None, fx=2, fy=2), "0123456789,")
    if not re.fullmatch(r"[0-9]{1,3}(?:,[0-9]{3})*", raw):
        return None
    return count, int(raw.replace(",", ""))
