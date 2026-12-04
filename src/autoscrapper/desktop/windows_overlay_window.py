"""Native Windows scan overlay, run in its own process by the overlay controller."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from functools import lru_cache
import json
import queue
import sys
import threading
import time

from PIL import Image, ImageDraw, ImageFont, ImageWin
import win32con
import win32gui

COLORS = {
    "KEEP": "#86efac",
    "RECYCLE": "#93c5fd",
    "SELL": "#fde047",
    "SKIP": "#fdba74",
    "UNREADABLE": "#fdba74",
    "RETRYING": "#c4b5fd",
}
ACTIONS = {
    "KEEP": "KEPT",
    "RECYCLE": "RECYCLED",
    "SELL": "SOLD",
    "SKIP": "SKIPPED",
    "UNREADABLE": "UNREADABLE",
}
FOREGROUND = "#e5e7eb"
SECONDARY = "#a9b7ca"


@lru_cache(maxsize=64)
def _font(pixels: int, bold: bool):
    try:
        return ImageFont.truetype("consolab.ttf" if bold else "consola.ttf", pixels)
    except OSError:
        return ImageFont.load_default(size=pixels)


def _render(state: dict, width: int, height: int) -> Image.Image:
    image = Image.new("RGB", (width, height), "#0b1220")
    draw = ImageDraw.Draw(image)
    scale = min(width / 640, height / 360)
    left = (width - 640 * scale) / 2

    def measure(value, size, bold=False):
        font = _font(max(1, round(size * scale)), bold)
        return font.getlength(value) / scale

    def text(
        value, x, y, width, height, size, *, bold=False, color=FOREGROUND, right=False
    ):
        value = str(value)
        if not value or width <= 0:
            return
        font = _font(max(1, round(size * scale)), bold)
        limit = width * scale
        if font.getlength(value) > limit:
            if font.getlength("…") > limit:
                return
            lo, hi = 0, len(value)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if font.getlength(value[:mid] + "…") <= limit:
                    lo = mid
                else:
                    hi = mid - 1
            value = value[:lo] + "…"
        xy = (left + (x + width if right else x) * scale, (y + height / 2) * scale)
        draw.text(xy, value, font=font, fill=color, anchor="rm" if right else "lm")

    def rule(y):
        draw.line(
            (left + 20 * scale, y * scale, left + 620 * scale, y * scale),
            fill="#334155",
            width=max(1, round(scale)),
        )

    phase = state.get("phase") or "Scanning…"
    page = state.get("page", 1)
    suffix = f"· Page {page}"
    if state.get("dry_run"):
        suffix = f"· Dry run {suffix}"
    suffix_width = measure(suffix, 24)
    phase_width = min(measure(phase, 28, True), 580 - suffix_width)
    text(phase, 20, 24, phase_width + 1, 42, 28, bold=True, color="#7dd3fc")
    text(suffix, 40 + phase_width, 24, suffix_width + 1, 42, 24, color=SECONDARY)

    completed = int(state.get("completed", 0))
    count_width = measure(str(completed), 48, True)
    text(completed, 20, 90, count_width + 1, 66, 48, bold=True)
    text(
        "items processed",
        40 + count_width,
        90,
        580 - count_width,
        66,
        32,
        bold=True,
    )
    rule(164)

    retrying = state.get("retrying", False)
    text(
        "Current item" if retrying else "Last item",
        20,
        175,
        600,
        30,
        22,
        color=SECONDARY,
    )
    outcome = "RETRYING" if retrying else state.get("outcome", "")
    action = (
        outcome
        if state.get("dry_run") and outcome in {"KEEP", "RECYCLE", "SELL"}
        else ACTIONS.get(outcome, outcome)
    )
    action_width = measure(action, 48, True)
    item_width = 580 - action_width if action else 600
    text(state.get("item") or "—", 20, 205, item_width, 56, 40, bold=True)
    text(
        action,
        620 - action_width,
        205,
        action_width + 1,
        56,
        48,
        bold=True,
        color=COLORS.get(outcome, FOREGROUND),
        right=True,
    )
    rule(269)

    counts = state.get("counts", {})
    entries = [
        (key, int(counts.get(key, 0)))
        for key in ACTIONS
        if key in {"KEEP", "RECYCLE", "SELL"} or counts.get(key, 0)
    ]
    for size in range(24, 11, -1):
        widths = [
            (measure(f"{key} ", size), measure(str(count), size, True))
            for key, count in entries
        ]
        if sum(a + b for a, b in widths) + 20 * (len(entries) - 1) <= 600:
            break
    x = 20
    for (key, count), (label_width, number_width) in zip(entries, widths):
        text(f"{key} ", x, 278, label_width + 1, 32, size, color=COLORS[key])
        text(count, x + label_width, 278, number_width + 1, 32, size, bold=True)
        x += label_width + number_width + 20

    elapsed = state.get("elapsed")
    seconds = max(0, int(elapsed or 0))
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    duration = (
        f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        if hours
        else f"{minutes:02d}:{seconds:02d}"
    )
    speed = completed / elapsed if elapsed and elapsed > 0 else 0
    text(
        f"{duration} elapsed · {speed:.2f} items/s",
        20,
        313,
        600,
        34,
        26,
        color=SECONDARY,
    )
    return image


class OverlayWindow:
    def __init__(self) -> None:
        self.bitmap: ImageWin.Dib | None = None
        self.rect: tuple[int, int, int, int] | None = None
        window_class = win32gui.WNDCLASS()
        window_class.hInstance = win32gui.GetModuleHandle(None)
        window_class.lpszClassName = "AutoScrapperScanOverlay"
        window_class.lpfnWndProc = {win32con.WM_PAINT: self.paint}
        atom = win32gui.RegisterClass(window_class)
        styles = (
            win32con.WS_EX_TOOLWINDOW
            | win32con.WS_EX_NOACTIVATE
            | win32con.WS_EX_LAYERED
            | win32con.WS_EX_TRANSPARENT
        )
        self.hwnd = win32gui.CreateWindowEx(
            styles,
            atom,
            "AutoScrapper scan",
            win32con.WS_POPUP,
            0,
            0,
            0,
            0,
            0,
            0,
            window_class.hInstance,
            None,
        )

    def paint(self, hwnd, message, wparam, lparam):
        dc, paint = win32gui.BeginPaint(hwnd)
        try:
            if self.bitmap is not None:
                self.bitmap.draw(dc, win32gui.GetClientRect(hwnd))
        finally:
            win32gui.EndPaint(hwnd, paint)
        return 0

    def refresh(self, target: int, state: dict, updated: bool) -> None:
        visible = win32gui.IsWindowVisible(self.hwnd)
        if win32gui.GetForegroundWindow() != target or win32gui.IsIconic(target):
            if visible:
                win32gui.ShowWindow(self.hwnd, win32con.SW_HIDE)
            return
        rect = win32gui.GetWindowRect(target)
        reposition = not visible or rect != self.rect
        if not updated and not reposition:
            return
        left, top, right, bottom = rect
        width = max(1, (right - left) // 3)
        height = max(1, (bottom - top) // 3)
        self.bitmap = ImageWin.Dib(_render(state, width, height))
        if reposition:
            win32gui.SetWindowPos(
                self.hwnd,
                win32con.HWND_TOPMOST,
                right - width,
                top,
                width,
                height,
                win32con.SWP_NOACTIVATE | win32con.SWP_SHOWWINDOW,
            )
            self.rect = rect
        win32gui.InvalidateRect(self.hwnd, None, False)
        win32gui.UpdateWindow(self.hwnd)


def _reply(message: dict) -> None:
    print(json.dumps(message), flush=True)


def _read_updates(messages):
    try:
        for line in sys.stdin:
            messages.put(json.loads(line))
    finally:
        messages.put(None)


def main() -> None:
    window = None
    try:
        target = json.loads(sys.stdin.readline())["hwnd"]
        if not win32gui.IsWindow(target):
            raise RuntimeError("Game window no longer exists")

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        set_dpi = user32.SetThreadDpiAwarenessContext
        set_dpi.argtypes = [wintypes.HANDLE]
        set_dpi.restype = wintypes.HANDLE
        if not set_dpi(-4):  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
            raise ctypes.WinError(ctypes.get_last_error())
        window = OverlayWindow()
        win32gui.SetLayeredWindowAttributes(window.hwnd, 0, 255, win32con.LWA_ALPHA)
        exclude_from_capture = user32.SetWindowDisplayAffinity
        exclude_from_capture.argtypes = [wintypes.HWND, wintypes.DWORD]
        exclude_from_capture.restype = wintypes.BOOL
        if not exclude_from_capture(window.hwnd, 0x11):  # WDA_EXCLUDEFROMCAPTURE
            raise ctypes.WinError(ctypes.get_last_error())

        state = {}
        window.refresh(target, state, True)
        _reply({"ready": True})
        messages = queue.SimpleQueue()
        threading.Thread(target=_read_updates, args=(messages,), daemon=True).start()
        while (
            not win32gui.PumpWaitingMessages()
            and win32gui.IsWindow(target)
            and win32gui.IsWindow(window.hwnd)
        ):
            updated = False
            while not messages.empty():
                state = messages.get_nowait()
                if state is None:
                    return
                updated = True
            window.refresh(target, state, updated)
            time.sleep(0.05)
    except Exception as error:
        _reply({"error": str(error)})
    finally:
        if window is not None and win32gui.IsWindow(window.hwnd):
            win32gui.DestroyWindow(window.hwnd)


if __name__ == "__main__":
    main()
