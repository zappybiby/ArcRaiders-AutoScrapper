from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Dict, List, Literal, Optional, Tuple

import cv2
import numpy as np

from .debug_images import save_debug_image
from .tesseract import image_to_data, image_to_string, read_single_line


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


def clean_ocr_text(raw: str) -> str:
    text = " ".join(raw.split())
    text = re.sub(r"[^-A-Za-z0-9 '()\\]+", "", text)
    return text.strip()


def preprocess_for_ocr(roi_bgr: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2GRAY)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return binary


def _extract_title_from_data(
    ocr_data: Dict[str, List],
    image_height: int,
    top_fraction: float = 0.22,
) -> Tuple[str, str]:
    """
    Choose the best-confidence line near the top of the infobox as the title.
    """
    texts = ocr_data.get("text", [])
    if not texts:
        return "", ""

    cutoff = max(1.0, float(image_height) * top_fraction)
    groups: Dict[Tuple[int, int, int, int], List[int]] = {}
    n = len(texts)
    for i in range(n):
        raw_text = texts[i] or ""
        cleaned = clean_ocr_text(raw_text)
        if not cleaned:
            continue

        top = float(ocr_data["top"][i])
        height = float(ocr_data["height"][i])
        center_y = top + (height / 2.0)
        if center_y > cutoff:
            continue

        key = (
            int(ocr_data["page_num"][i]),
            int(ocr_data["block_num"][i]),
            int(ocr_data["par_num"][i]),
            int(ocr_data["line_num"][i]),
        )
        groups.setdefault(key, []).append(i)

    if not groups:
        return "", ""

    def _group_score(indices: List[int]) -> float:
        confs = []
        for idx in indices:
            try:
                confs.append(float(ocr_data["conf"][idx]))
            except Exception:
                continue
        return sum(confs) / len(confs) if confs else -1.0

    best_key = max(groups.keys(), key=lambda k: _group_score(groups[k]))
    ordered_indices = sorted(groups[best_key])
    cleaned_parts = [
        clean_ocr_text(texts[i] or "") for i in ordered_indices if texts[i]
    ]
    raw_parts = [(texts[i] or "").strip() for i in ordered_indices if texts[i]]
    cleaned = " ".join(p for p in cleaned_parts if p).strip()
    raw = " ".join(p for p in raw_parts if p).strip()
    return cleaned, raw


def _extract_action_line_bbox(
    ocr_data: Dict[str, List],
    target: Literal["sell", "recycle"],
) -> Optional[Tuple[int, int, int, int]]:
    """
    Given OCR data, return a bbox (left, top, w, h) for
    the line containing the target action (infobox-relative coords).
    """
    groups: Dict[Tuple[int, int, int, int], List[int]] = {}
    texts = ocr_data.get("text", [])
    n = len(texts)
    for i in range(n):
        raw_text = texts[i] or ""
        cleaned = re.sub(r"[^a-z]", "", raw_text.lower())
        if not cleaned or target not in cleaned:
            continue
        key = (
            int(ocr_data["page_num"][i]),
            int(ocr_data["block_num"][i]),
            int(ocr_data["par_num"][i]),
            int(ocr_data["line_num"][i]),
        )
        groups.setdefault(key, []).append(i)

    if not groups:
        return None

    def _group_score(indices: List[int]) -> float:
        confs = []
        for idx in indices:
            conf_str = ocr_data["conf"][idx]
            try:
                confs.append(float(conf_str))
            except Exception:
                continue
        return sum(confs) / len(confs) if confs else -1.0

    best_key = max(groups.keys(), key=lambda k: _group_score(groups[k]))
    indices = groups[best_key]
    lefts = [int(ocr_data["left"][i]) for i in indices]
    tops = [int(ocr_data["top"][i]) for i in indices]
    rights = [int(ocr_data["left"][i]) + int(ocr_data["width"][i]) for i in indices]
    bottoms = [int(ocr_data["top"][i]) + int(ocr_data["height"][i]) for i in indices]

    x1, y1 = min(lefts), min(tops)
    x2, y2 = max(rights), max(bottoms)
    return x1, y1, max(1, x2 - x1), max(1, y2 - y1)


def find_action_bbox_by_ocr(
    infobox_bgr: np.ndarray,
    target: Literal["sell", "recycle"],
) -> Tuple[Optional[Tuple[int, int, int, int]], np.ndarray]:
    """
    Run OCR over the full infobox to locate the line containing the target
    action. Returns (bbox, processed_image) where bbox is infobox-relative.
    """
    processed = preprocess_for_ocr(infobox_bgr)
    save_debug_image(f"infobox_action_{target}_processed", processed)
    try:
        data = image_to_data(processed)
    except Exception as exc:
        print(
            f"[vision_ocr] ocr_backend image_to_data failed for target={target}; falling back to no bbox. "
            f"error={exc}",
            flush=True,
        )
        return None, processed

    bbox = _extract_action_line_bbox(data, target)
    return bbox, processed


def ocr_infobox(infobox_bgr: np.ndarray) -> InfoboxOcrResult:
    """
    OCR the full infobox once to derive the title and action line positions.
    """
    preprocess_start = time.perf_counter()
    save_debug_image("infobox_raw", infobox_bgr)
    processed = preprocess_for_ocr(infobox_bgr)
    save_debug_image("infobox_processed", processed)
    preprocess_time = time.perf_counter() - preprocess_start

    ocr_time = 0.0
    try:
        ocr_start = time.perf_counter()
        data = image_to_data(processed)
        ocr_time = time.perf_counter() - ocr_start
    except Exception as exc:
        print(
            f"[vision_ocr] ocr_backend image_to_data failed for full infobox; "
            f"falling back to empty OCR result. error={exc}",
            flush=True,
        )
        return InfoboxOcrResult(
            item_name="",
            raw_item_text="",
            sell_bbox=None,
            recycle_bbox=None,
            processed=processed,
            preprocess_time=preprocess_time,
            ocr_time=ocr_time,
            ocr_failed=True,
        )

    item_name, raw_item_text = _extract_title_from_data(data, processed.shape[0])
    sell_bbox = _extract_action_line_bbox(data, "sell")
    recycle_bbox = _extract_action_line_bbox(data, "recycle")
    return InfoboxOcrResult(
        item_name=item_name,
        raw_item_text=raw_item_text,
        sell_bbox=sell_bbox,
        recycle_bbox=recycle_bbox,
        processed=processed,
        preprocess_time=preprocess_time,
        ocr_time=ocr_time,
    )


def ocr_item_name(roi_bgr: np.ndarray) -> str:
    """
    OCR the item name from the pre-cropped title ROI.
    """
    if roi_bgr.size == 0:
        return ""

    processed = preprocess_for_ocr(roi_bgr)
    raw = image_to_string(processed)
    return clean_ocr_text(raw)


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
