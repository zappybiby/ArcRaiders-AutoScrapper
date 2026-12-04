from __future__ import annotations

import threading
import time
from typing import Optional

from pynput import keyboard, mouse
from Xlib import X

from . import linux_xwayland as xwayland
from .stop_key import DEFAULT_STOP_KEY, normalize_stop_key

_MOUSE = mouse.Controller()
_KEY_STATE: set[object] = set()
_KEY_LATCH: set[str] = set()
_LISTENER: Optional[keyboard.Listener] = None
_LISTENER_LOCK = threading.Lock()
_KEY_STATE_LOCK = threading.Lock()

_SPECIAL_KEYS: dict[object, str] = {}


def _register_special_key(attr: str, canonical: str) -> None:
    key_obj = getattr(keyboard.Key, attr, None)
    if key_obj is not None:
        _SPECIAL_KEYS[key_obj] = canonical


for _attr, _canonical in (
    ("esc", "escape"),
    ("enter", "enter"),
    ("space", "space"),
    ("tab", "tab"),
    ("backspace", "backspace"),
    ("delete", "delete"),
    ("insert", "insert"),
    ("home", "home"),
    ("end", "end"),
    ("page_up", "pageup"),
    ("page_down", "pagedown"),
    ("up", "up"),
    ("down", "down"),
    ("left", "left"),
    ("right", "right"),
    ("f1", "f1"),
    ("f2", "f2"),
    ("f3", "f3"),
    ("f4", "f4"),
    ("f5", "f5"),
    ("f6", "f6"),
    ("f7", "f7"),
    ("f8", "f8"),
    ("f9", "f9"),
    ("f10", "f10"),
    ("f11", "f11"),
    ("f12", "f12"),
):
    _register_special_key(_attr, _canonical)


def _canonical_linux_key(key: object) -> Optional[str]:
    special = _SPECIAL_KEYS.get(key)
    if special is not None:
        return special
    if isinstance(key, keyboard.KeyCode) and key.char:
        return normalize_stop_key(key.char)
    return None


def _ensure_key_listener() -> None:
    global _LISTENER
    if _LISTENER is not None:
        return
    with _LISTENER_LOCK:
        if _LISTENER is not None:
            return

        def on_press(key) -> None:
            canonical = _canonical_linux_key(key)
            with _KEY_STATE_LOCK:
                _KEY_STATE.add(key)
                if canonical:
                    _KEY_LATCH.add(canonical)

        def on_release(key) -> None:
            with _KEY_STATE_LOCK:
                _KEY_STATE.discard(key)

        listener = keyboard.Listener(on_press=on_press, on_release=on_release)
        listener.daemon = True
        listener.start()
        _LISTENER = listener


def key_pressed(stop_key: str = DEFAULT_STOP_KEY) -> bool:
    _ensure_key_listener()
    canonical_target = normalize_stop_key(stop_key)
    with _KEY_STATE_LOCK:
        for active in _KEY_STATE:
            if _canonical_linux_key(active) == canonical_target:
                return True
        if canonical_target in _KEY_LATCH:
            _KEY_LATCH.discard(canonical_target)
            return True
        return False


def request_mouse_control_if_needed() -> bool:
    if xwayland.mouse_control_preauthorized():
        return False
    # XWayland grants access to the XTEST connection. A relative (0, 0)
    # event uses pynput's connection without moving the pointer or clicking.
    connection = _MOUSE._display
    connection.xtest_fake_input(X.MotionNotify, detail=1, x=0, y=0)
    connection.flush()
    return True


def position() -> tuple[int, int]:
    return _MOUSE.position


def moveTo(x: int, y: int, duration: float = 0.0) -> None:
    x = int(x)
    y = int(y)
    if duration <= 0:
        xwayland.check_input()
        _MOUSE.position = (x, y)
        return

    start_x, start_y = _MOUSE.position
    steps = max(1, int(duration / 0.01))
    sleep_time = duration / steps
    for i in range(1, steps + 1):
        nx = start_x + (x - start_x) * (i / steps)
        ny = start_y + (y - start_y) * (i / steps)
        xwayland.check_input()
        _MOUSE.position = (int(nx), int(ny))
        time.sleep(sleep_time)


def _click(x: int, y: int, button: mouse.Button) -> None:
    moveTo(x, y)
    xwayland.check_click(_MOUSE, (x, y))
    _MOUSE.click(button, 1)


def leftClick(x: int, y: int) -> None:
    _click(x, y, mouse.Button.left)


def rightClick(x: int, y: int) -> None:
    _click(x, y, mouse.Button.right)


def vscroll(clicks: int, interval: float = 0.0) -> None:
    if clicks == 0:
        return
    step = 1 if clicks > 0 else -1
    for _ in range(abs(clicks)):
        xwayland.check_input()
        _MOUSE.scroll(0, step)
        if interval > 0:
            time.sleep(interval)
