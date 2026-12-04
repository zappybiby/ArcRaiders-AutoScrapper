from __future__ import annotations

import re
import time
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Optional, Tuple

import cv2
import numpy as np

from .debug_images import save_debug_image
from .infobox import menu_header
from .layout import inventory_count_rect
from .tesseract import read_single_line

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


def _word_columns(dark: np.ndarray) -> list[np.ndarray]:
    columns = np.flatnonzero(dark.any(axis=0))
    word_gap = max(2, round(0.4 * dark.shape[0]))
    return np.split(columns, np.flatnonzero(np.diff(columns) - 1 >= word_gap) + 1)


def _tier_spans(
    dark: np.ndarray, words: list[np.ndarray], max_bar_width: float
) -> Iterator[tuple[int, int, str]]:
    """Yield isolated words made entirely of one, two, or three vertical strokes."""
    height = dark.shape[0]
    for index, word in enumerate(words):
        if not len(word) or word[-1] - word[0] + 1 > 1.4 * height:
            continue
        bars = np.split(word, np.flatnonzero(np.diff(word) > 1) + 1)
        if len(bars) <= 3 and all(
            len(bar) <= max_bar_width
            and dark[:, bar].all(axis=0).any()
            and np.all(dark[:, bar].mean(axis=0) >= 0.65)
            for bar in bars
        ):
            start = (words[index - 1][-1] + word[0]) // 2 if index else 0
            end = (
                (word[-1] + words[index + 1][0]) // 2
                if index + 1 < len(words)
                else dark.shape[1]
            )
            yield int(start), int(end), "I" * len(bars)


def _read_title_line(
    gray: np.ndarray,
    bounds: tuple[int, int, int, int],
    *,
    expected_heading: str | None = None,
) -> str:
    x, y, w, h = bounds
    pad = max(1, round(h / 4))
    left = max(0, x - pad)
    line = gray[max(0, y - pad) : y + h + pad, left : x + w + pad]
    paper = float(np.median(line[0]))
    cutoff = (float(line.min()) + paper) / 2
    scale = 24 / h
    enlarged = cv2.resize(line, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    binary = cv2.threshold(enlarged, cutoff, 255, cv2.THRESH_BINARY)[1]
    save_debug_image("menu_title", binary)

    # Tesseract can collapse III to I. Read the words on either side separately.
    ink = gray[y : y + h, x : x + w]
    dark = ink < paper - (paper - float(ink.min())) / 4
    printed_words = _word_columns(dark)
    max_bar_width = max(2, 0.36 * h)
    # Bold dialog strokes can round up to the next pixel at fractional UI scales.
    if expected_heading is not None:
        max_bar_width = round(max_bar_width)
    spans = list(_tier_spans(dark, printed_words, max_bar_width))
    if expected_heading is not None:
        # OCR can also drop a whole tier when the strokes run together.
        if len(printed_words) != len(expected_heading.split()):
            return ""
        if [tier for _, _, tier in spans] != re.findall(
            r"\bI{1,3}\b", expected_heading
        ):
            return ""
    words = []
    start = 0
    spans.append((w, w, ""))
    for first, last, tier in spans:
        if first > start:
            lo = round((x - left + start) * scale) if start else 0
            hi = round((x - left + first) * scale) if first < w else binary.shape[1]
            part = binary[:, lo:hi]
            padded = cv2.copyMakeBorder(
                part, 8, 8, 8, 8, cv2.BORDER_CONSTANT, value=255
            )
            text = read_single_line(padded, TITLE_CHARACTERS)
            if not text:
                return ""
            words.append(text)
        if tier:
            words.append(tier)
        start = last
    return " ".join(words)


def confirmation_heading_matches(gray: np.ndarray, expected: str) -> bool:
    """Require the complete heading and visible strokes for each tier I, II or III."""
    if not gray.size:
        return False
    _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    x, y, w, h = cv2.boundingRect(ink)
    if x == 0 or y == 0 or x + w == gray.shape[1] or y + h == gray.shape[0]:
        return False
    title = _read_title_line(
        cv2.bitwise_not(ink), (x, y, w, h), expected_heading=expected
    )
    return title == expected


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


def _action_bounds(
    gray: np.ndarray, action: str, scale: float
) -> tuple[int, int, int, int] | None:
    height = gray.shape[0]
    source = _action_template(action)
    search = gray[height // 2 :, : round(90 * scale)]
    sigma = 1.25 * scale
    search = cv2.GaussianBlur(search, (0, 0), sigma)
    # Small fonts can round to a different pixel height from the menu divider.
    for offset in (0, -1, 1, -2, 2):
        factor = scale + offset / source.shape[0]
        template = cv2.resize(
            source,
            None,
            fx=factor,
            fy=factor,
            interpolation=cv2.INTER_AREA if factor < 1 else cv2.INTER_CUBIC,
        )
        h, w = template.shape
        if h > search.shape[0] or w > search.shape[1]:
            continue
        template = cv2.GaussianBlur(template, (0, 0), sigma)
        scores = cv2.matchTemplate(search, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score >= 0.88:
            return x, height // 2 + y, w, h
    return None


def ocr_infobox(infobox_bgr: np.ndarray) -> InfoboxOcrResult:
    start = time.perf_counter()
    gray = cv2.cvtColor(infobox_bgr, cv2.COLOR_BGR2GRAY)
    header = menu_header(gray)
    if header is None:
        return InfoboxOcrResult(
            "", "", None, None, gray, time.perf_counter() - start, 0
        )
    line_height, title_lines = header
    # The reference menu used for the command templates has a 44-pixel header.
    scale = line_height / 44
    sell = _action_bounds(gray, "sell", scale)
    recycle = _action_bounds(gray, "recycle", scale)
    preprocess_time = time.perf_counter() - start
    start = time.perf_counter()
    words = [_read_title_line(gray, bounds) for bounds in title_lines]
    title = " ".join(words) if all(words) else ""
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
