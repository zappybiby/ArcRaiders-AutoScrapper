from __future__ import annotations

import os
import sys
import threading
import time
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Tuple

import cv2
import mss
import numpy as np

from .input import abort_if_escape_pressed, sleep_with_abort
from .stop_key import DEFAULT_STOP_KEY

XWAYLAND_SESSION = sys.platform.startswith("linux") and (
    os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
    or (
        not os.environ.get("XDG_SESSION_TYPE")
        and bool(os.environ.get("WAYLAND_DISPLAY"))
    )
)
if TYPE_CHECKING or not XWAYLAND_SESSION:
    import pymonctl as pmc
    import pywinctl as pwc

if XWAYLAND_SESSION:
    from . import linux_xwayland as xwayland


# Target window
def _default_target_app() -> str:
    if sys.platform.startswith("linux"):
        return "Arc Raiders"
    return "PioneerGame.exe"


TARGET_APP = os.environ.get("AUTOSCRAPPER_TARGET_APP") or _default_target_app()
WINDOW_TIMEOUT = 30.0
WINDOW_POLL_INTERVAL = 0.05

_MSS_LOCAL = threading.local()


@dataclass(frozen=True)
class WindowSnapshot:
    win_left: int
    win_top: int
    win_width: int
    win_height: int
    work_area: Tuple[int, int, int, int]
    mon_left: int
    mon_top: int
    mon_right: int
    mon_bottom: int
    xwayland_id: int | None = None
    window_id: int | None = None

    @contextmanager
    def scan_session(self):
        bounds = (self.win_left, self.win_top, self.win_width, self.win_height)
        session = (
            xwayland.scan_window(self.xwayland_id, bounds)
            if self.xwayland_id is not None
            else nullcontext()
        )
        with session, _scan_target.set(self):
            yield


_scan_target: ContextVar[WindowSnapshot | None] = ContextVar(
    "scan_target", default=None
)


def require_active_scan_window() -> None:
    """Verify the original game client before capturing or sending mouse input."""
    target = _scan_target.get()
    if target is not None and target.xwayland_id is not None:
        xwayland.check_input()
        return
    if target is None or target.window_id is None:
        if get_active_target_window() is None:
            raise RuntimeError("Scan stopped because ARC Raiders lost focus.")
        return
    active = pwc.getActiveWindow()
    if active is None or active.getHandle() != target.window_id:
        raise RuntimeError("Scan stopped because ARC Raiders lost focus.")
    if _client_bounds(active) != (
        target.win_left,
        target.win_top,
        target.win_width,
        target.win_height,
    ):
        raise RuntimeError("The game window moved or changed size. Restart the scan.")


def _client_bounds(window):
    if sys.platform == "win32":
        left, top, right, bottom = window.getClientFrame()
        return left, top, right - left, bottom - top
    return tuple(window.box)


def get_active_target_window(target_app: str = TARGET_APP) -> pwc.Window | int | None:
    """
    Return the active window if it matches the target app; otherwise None.
    """
    if XWAYLAND_SESSION:
        return xwayland.active_target(target_app)
    win = pwc.getActiveWindow()
    if win is None:
        return None
    target_lower = target_app.lower()
    app = (win.getAppName() or "").lower()
    title = ""
    if hasattr(win, "title"):
        title = getattr(win, "title") or ""
    if not title and hasattr(win, "getTitle"):
        try:
            title = win.getTitle() or ""
        except Exception:
            title = ""
    title_lower = title.lower()
    if target_lower in app or (title_lower and target_lower in title_lower):
        return win
    return None


def build_window_snapshot(win: pwc.Window | int) -> WindowSnapshot:
    """
    Capture window bounds and display metadata for the current target window.
    """
    if isinstance(win, int):
        bounds, monitor, work_area = xwayland.window_geometry(win)
        return WindowSnapshot(*bounds, work_area, *monitor, xwayland_id=win)

    display_names = win.getDisplay()
    if not display_names:
        raise RuntimeError("Unable to determine which monitor the target window is on.")
    if len(display_names) > 1:
        joined = ", ".join(display_names)
        raise RuntimeError(
            f"Target window spans multiple monitors ({joined}); move it fully onto one display."
        )

    display_name = display_names[0]
    monitor = pmc.findMonitorWithName(display_name)
    if monitor is None:
        raise RuntimeError(f"Unable to find monitor {display_name!r}.")
    monitor_rect = monitor.rect
    work_area = monitor.workarea
    if monitor_rect is None or work_area is None:
        raise RuntimeError(f"Unable to read bounds for monitor {display_name!r}.")

    # Full monitor bounds include taskbars/docks, unlike the usable work area.
    mon_left, mon_top, mon_right, mon_bottom = monitor_rect
    win_left, win_top, win_width, win_height = _client_bounds(win)
    return WindowSnapshot(
        win_left=win_left,
        win_top=win_top,
        win_width=win_width,
        win_height=win_height,
        work_area=work_area,
        mon_left=mon_left,
        mon_top=mon_top,
        mon_right=mon_right,
        mon_bottom=mon_bottom,
        window_id=win.getHandle(),
    )


def wait_for_target_window(
    target_app: str = TARGET_APP,
    timeout: float = WINDOW_TIMEOUT,
    poll_interval: float = WINDOW_POLL_INTERVAL,
    stop_key: str = DEFAULT_STOP_KEY,
) -> pwc.Window | int:
    """
    Wait until the active window belongs to the target process.
    """
    start = time.monotonic()

    while time.monotonic() - start < timeout:
        abort_if_escape_pressed(stop_key)
        win = get_active_target_window(target_app=target_app)
        if win is not None:
            return win
        sleep_with_abort(poll_interval, stop_key=stop_key)

    raise TimeoutError(f"Timed out waiting for active window {target_app!r}")


def _get_mss() -> mss.MSS:
    """Lazily create a screen capture instance for the current thread."""
    if sys.platform not in ("win32", "linux"):
        raise RuntimeError(
            "Screen capture requires Windows or Linux; this build targets X11/XWayland."
        )

    sct = getattr(_MSS_LOCAL, "instance", None)
    if sct is None:
        sct = mss.MSS()
        _MSS_LOCAL.instance = sct
    return sct


def _reset_mss() -> None:
    """
    Drop the current thread-local MSS instance so the next capture recreates it.
    """
    sct = getattr(_MSS_LOCAL, "instance", None)
    if sct is None:
        return

    close = getattr(sct, "close", None)
    if callable(close):
        try:
            close()
        except Exception:
            pass
    _MSS_LOCAL.instance = None


def _is_mss_thread_handle_error(exc: Exception) -> bool:
    """
    Detect stale-thread-handle MSS failures that can recover by recreating MSS.
    """
    text = str(exc).lower()
    return "srcdc" in text or "thread._local" in text


def capture_region(region: Tuple[int, int, int, int]) -> np.ndarray:
    """
    Capture a BGR screenshot of the given region (left, top, width, height).
    """
    left, top, width, height = region
    if width <= 0 or height <= 0:
        raise ValueError(f"Invalid capture region size: width={width}, height={height}")

    if XWAYLAND_SESSION:
        return xwayland.capture_region(region)

    sct = _get_mss()
    bbox = {
        "left": int(left),
        "top": int(top),
        "width": int(width),
        "height": int(height),
    }

    try:
        shot = sct.grab(bbox)
    except Exception as exc:
        if _is_mss_thread_handle_error(exc):
            _reset_mss()
            try:
                shot = _get_mss().grab(bbox)
            except Exception as retry_exc:
                raise RuntimeError(
                    f"mss failed to capture the requested region {bbox}: {retry_exc}"
                ) from retry_exc
        else:
            raise RuntimeError(
                f"mss failed to capture the requested region {bbox}: {exc}"
            ) from exc

    frame = np.asarray(shot)
    if frame.shape[2] == 4:
        return cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
    return np.ascontiguousarray(frame)
