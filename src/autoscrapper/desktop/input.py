from __future__ import annotations

import sys
import time

from .stop_key import DEFAULT_STOP_KEY

if sys.platform == "win32":
    from . import windows_input as driver
elif sys.platform.startswith("linux"):
    from . import linux_input as driver
else:
    raise RuntimeError(f"Unsupported platform for input driver: {sys.platform}")

ACTION_DELAY = 0.05
MOVE_DURATION = 0.05


def stop_key_pressed(stop_key: str = DEFAULT_STOP_KEY) -> bool:
    """
    Detect whether the configured stop key is currently pressed.
    """
    return driver.key_pressed(stop_key)


def abort_if_escape_pressed(stop_key: str = DEFAULT_STOP_KEY) -> None:
    """
    Raise KeyboardInterrupt if the configured stop key is down.
    """
    if stop_key_pressed(stop_key):
        raise KeyboardInterrupt(f"{stop_key} pressed")


def sleep_with_abort(duration: float, *, stop_key: str = DEFAULT_STOP_KEY) -> None:
    """
    Sleep for a specific duration and honor configured abort key presses.
    """
    time.sleep(duration)
    abort_if_escape_pressed(stop_key)


def pause_action(
    duration: float = ACTION_DELAY, *, stop_key: str = DEFAULT_STOP_KEY
) -> None:
    """
    Standard pause to keep a safe delay between input/processing steps.
    """
    sleep_with_abort(duration, stop_key=stop_key)


def timed_action(func, *args, stop_key: str = DEFAULT_STOP_KEY, **kwargs) -> None:
    """
    Run an input action while checking for configured abort key presses.
    """
    abort_if_escape_pressed(stop_key)
    func(*args, **kwargs)


def click_absolute(
    x: int,
    y: int,
    pause: float = ACTION_DELAY,
    *,
    stop_key: str = DEFAULT_STOP_KEY,
) -> None:
    timed_action(driver.leftClick, x, y, stop_key=stop_key)
    pause_action(pause, stop_key=stop_key)


def click_window_relative(
    x: int,
    y: int,
    window_left: int,
    window_top: int,
    pause: float = ACTION_DELAY,
    *,
    stop_key: str = DEFAULT_STOP_KEY,
) -> None:
    click_absolute(
        int(window_left + x), int(window_top + y), pause=pause, stop_key=stop_key
    )


def move_absolute(
    x: int,
    y: int,
    duration: float = MOVE_DURATION,
    pause: float = ACTION_DELAY,
    *,
    stop_key: str = DEFAULT_STOP_KEY,
) -> None:
    timed_action(driver.moveTo, x, y, duration=duration, stop_key=stop_key)
    pause_action(pause, stop_key=stop_key)


def move_window_relative(
    x: int,
    y: int,
    window_left: int,
    window_top: int,
    duration: float = MOVE_DURATION,
    pause: float = ACTION_DELAY,
    *,
    stop_key: str = DEFAULT_STOP_KEY,
) -> None:
    move_absolute(
        int(window_left + x),
        int(window_top + y),
        duration=duration,
        pause=pause,
        stop_key=stop_key,
    )
