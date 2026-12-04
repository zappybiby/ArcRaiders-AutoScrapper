from __future__ import annotations

import queue
import traceback
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

from ..config import ScanSettings
from ..desktop.stop_key import stop_key_label
from ..desktop.window_capture import WindowSnapshot
from ..scanner.progress import ScanProgress
from ..scanner.warmup import start_background_warmup, warmup_status


@dataclass(frozen=True)
class ScanUpdate:
    kind: str
    payload: dict


def _com_error_details(exc: BaseException) -> Optional[tuple[int, str, str]]:
    args = getattr(exc, "args", ())
    if len(args) < 2 or not isinstance(args[0], int) or not isinstance(args[1], str):
        return None
    hresult = args[0]
    text = args[1]
    if hresult < 0:
        hresult_hex = f"0x{hresult & 0xFFFFFFFF:08X}"
    else:
        hresult_hex = f"0x{hresult:08X}"
    return hresult, text, hresult_hex


def _write_crash_report(content: str) -> Optional[str]:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = Path.cwd() / f"autoscrapper_crash_{timestamp}.log"
    try:
        path.write_text(content, encoding="utf-8")
    except Exception:
        return None
    return str(path)


def format_scan_error(exc: BaseException, *, context: str) -> str:
    trace = "".join(
        traceback.format_exception(type(exc), exc, exc.__traceback__)
    ).rstrip()
    lines = [context, "", f"{type(exc).__name__}: {exc}"]
    com_details = _com_error_details(exc)
    if com_details is not None:
        hresult, text, hresult_hex = com_details
        lines.append(f"COM error: {hresult_hex} ({text})")
    lines.extend(["", "Traceback:", trace])
    report_path = _write_crash_report("\n".join(lines))
    if report_path:
        lines.extend(["", f"Crash report: {report_path}"])
    return "\n".join(lines)


class TextualScanProgress(ScanProgress):
    def __init__(self, updates: "queue.Queue[ScanUpdate]") -> None:
        self._updates = updates

    def _emit(self, kind: str, **payload: object) -> None:
        self._updates.put(ScanUpdate(kind=kind, payload=payload))

    def start(self) -> None:
        self._emit("start")

    def stop(self) -> None:
        self._emit("stop")

    def set_total(self, total: Optional[int]) -> None:
        self._emit("total", total=total)

    def set_phase(self, phase: str) -> None:
        self._emit("phase", phase=phase)

    def set_mode(self, mode_label: str) -> None:
        self._emit("mode", mode_label=mode_label)

    def set_stash_label(self, stash_label: str) -> None:
        self._emit("stash", stash_label=stash_label)

    def set_pages_label(self, pages_label: str) -> None:
        self._emit("pages", pages_label=pages_label)

    def start_timer(self) -> None:
        self._emit("timer")

    def add_event(self, message: str, *, style: str = "dim") -> None:
        self._emit("event", message=message, style=style)

    def update_item(self, current_label: str, item_label: str, outcome: str) -> None:
        self._emit(
            "item",
            current_label=current_label,
            item_label=item_label,
            outcome=outcome,
        )

    def update_activity(
        self, *, page: Optional[int] = None, retrying: bool = False
    ) -> None:
        self._emit("activity", page=page, retrying=retrying)


def run_scan(
    window_snapshot: WindowSnapshot,
    settings: ScanSettings,
    dry_run: bool,
    updates: queue.Queue[ScanUpdate],
) -> None:
    progress = TextualScanProgress(updates)
    progress.set_phase("Initializing OCR…")
    start_background_warmup()
    try:
        from ..items import DEFAULT_RULES_PATH
        from ..inventory.debug_images import enable_ocr_debug
        from ..scanner.engine import scan_inventory

        status = warmup_status()
        if status.completed and status.failed and status.error:
            progress.add_event(
                f"Warmup failed; initializing OCR on demand ({status.error}).",
                style="yellow",
            )

        if settings.debug_ocr:
            enable_ocr_debug(Path("ocr_debug"))

        results, stats = scan_inventory(
            show_progress=False,
            apply_actions=not dry_run,
            actions_path=DEFAULT_RULES_PATH,
            profile_timing=settings.profile,
            stop_key=settings.stop_key,
            input_action_delay_ms=settings.input_action_delay_ms,
            cell_infobox_left_right_click_gap_ms=settings.cell_infobox_left_right_click_gap_ms,
            item_infobox_settle_delay_ms=settings.item_infobox_settle_delay_ms,
            post_sell_recycle_delay_ms=settings.post_sell_recycle_delay_ms,
            infobox_retries=settings.infobox_retries,
            infobox_retry_interval_ms=settings.infobox_retry_interval_ms,
            ocr_unreadable_retries=settings.ocr_unreadable_retries,
            ocr_retry_interval_ms=settings.ocr_retry_interval_ms,
            progress=progress,
            window_snapshot=window_snapshot,
        )
    except KeyboardInterrupt:
        updates.put(
            ScanUpdate(
                kind="error",
                payload={
                    "message": f"Aborted by {stop_key_label(settings.stop_key)} key."
                },
            )
        )
        return
    except ValueError as exc:
        updates.put(ScanUpdate(kind="error", payload={"message": f"Error: {exc}"}))
        return
    except TimeoutError as exc:
        updates.put(ScanUpdate(kind="error", payload={"message": str(exc)}))
        return
    except RuntimeError as exc:
        updates.put(ScanUpdate(kind="error", payload={"message": f"Fatal: {exc}"}))
        return
    except Exception as exc:  # pragma: no cover - safety net
        message = format_scan_error(exc, context="Unexpected error while scanning.")
        updates.put(ScanUpdate(kind="error", payload={"message": message}))
        return

    updates.put(ScanUpdate(kind="done", payload={"results": results, "stats": stats}))
