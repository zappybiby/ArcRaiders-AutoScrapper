from __future__ import annotations

import time
from typing import Optional

import pydirectinput as _pydirectinput
import win32api
import win32con

from .stop_key import DEFAULT_STOP_KEY, normalize_stop_key

_pydirectinput.FAILSAFE = False
_pydirectinput.PAUSE = 0

_SPECIAL_VK: dict[str, int] = {
    "escape": win32con.VK_ESCAPE,
    "enter": win32con.VK_RETURN,
    "space": win32con.VK_SPACE,
    "tab": win32con.VK_TAB,
    "backspace": win32con.VK_BACK,
    "delete": win32con.VK_DELETE,
    "insert": win32con.VK_INSERT,
    "home": win32con.VK_HOME,
    "end": win32con.VK_END,
    "pageup": win32con.VK_PRIOR,
    "pagedown": win32con.VK_NEXT,
    "left": win32con.VK_LEFT,
    "up": win32con.VK_UP,
    "right": win32con.VK_RIGHT,
    "down": win32con.VK_DOWN,
}


def _vk_code_for_stop_key(stop_key: str) -> Optional[int]:
    key = normalize_stop_key(stop_key)
    special = _SPECIAL_VK.get(key)
    if special is not None:
        return special
    if key.startswith("f") and key[1:].isdigit():
        number = int(key[1:])
        if 1 <= number <= 12:
            return win32con.VK_F1 + (number - 1)
    if len(key) == 1:
        if key.isalpha() or key.isdigit():
            return ord(key.upper())
        vk_scan = win32api.VkKeyScan(key)
        if vk_scan == -1:
            return None
        return vk_scan & 0xFF
    return None


def key_pressed(stop_key: str = DEFAULT_STOP_KEY) -> bool:
    vk = _vk_code_for_stop_key(stop_key)
    if vk is None:
        vk = _SPECIAL_VK["escape"]
    state = win32api.GetAsyncKeyState(vk)
    return bool(state & 0x8000) or bool(state & 0x0001)


def position() -> tuple[int, int]:
    return win32api.GetCursorPos()


def moveTo(x: int, y: int, duration: float = 0.0) -> None:
    _pydirectinput.moveTo(int(x), int(y), duration=duration)


def leftClick(x: int, y: int) -> None:
    _pydirectinput.click(x=int(x), y=int(y), button="left")


def rightClick(x: int, y: int) -> None:
    _pydirectinput.click(x=int(x), y=int(y), button="right")


def vscroll(clicks: int, interval: float = 0.0) -> None:
    if clicks == 0:
        return
    step = 1 if clicks > 0 else -1
    for _ in range(abs(clicks)):
        _pydirectinput.scroll(step)
        if interval > 0:
            time.sleep(interval)
