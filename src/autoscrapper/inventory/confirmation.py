"""Recognize the item and active button in a Sell or Recycle dialog."""

import cv2
import numpy as np

from .ocr import TITLE_CHARACTERS
from .tesseract import read_single_line


def confirmation_target(
    frame: np.ndarray, action: str, item_name: str
) -> tuple[int, int] | None:
    """Return the button center only when both labels agree with the selected rule."""
    if action not in {"SELL", "RECYCLE"} or not item_name:
        return None
    height, width = frame.shape[:2]
    scale = min(width / 1920, height / 1080)
    cream = cv2.inRange(frame, (185, 205, 220), (255, 255, 255))
    contours, _ = cv2.findContours(cream, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if not (
            650 * scale < w < 900 * scale and h > 200 * scale and x < width / 2 < x + w
        ):
            continue
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        heading = gray[
            y + int(w * 0.035) : y + int(w * 0.13),
            x + int(w * 0.04) : x + int(w * 0.95),
        ]
        if (
            read_single_line(heading, TITLE_CHARACTERS)
            != f"{action} {item_name.upper()}"
        ):
            continue
        left, top = x + w // 2, y + h
        footer = frame[top : top + round(w * 0.25), left : x + w]
        yellow = cv2.inRange(footer, (0, 130, 210), (100, 245, 255))
        buttons, _ = cv2.findContours(
            yellow, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )
        for button in buttons:
            bx, by, bw, bh = cv2.boundingRect(button)
            if not (0.35 * w < bw < 0.48 * w and 0.05 * w < bh < 0.1 * w):
                continue
            bx += left
            by += top
            label = gray[
                by + bh // 5 : by + bh - bh // 5, bx + bw // 7 : bx + bw - bw // 7
            ]
            label = cv2.resize(label, None, fx=2, fy=2)
            expected = "CONFIRM & SELL" if action == "SELL" else "RECYCLE"
            if read_single_line(label, "ABCDEFGHIJKLMNOPQRSTUVWXYZ &") == expected:
                return bx + bw // 2, by + bh // 2
    return None
