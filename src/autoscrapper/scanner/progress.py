from __future__ import annotations

from typing import Optional


class ScanProgress:
    def start(self) -> None:
        raise NotImplementedError

    def stop(self) -> None:
        raise NotImplementedError

    def set_total(self, total: Optional[int]) -> None:
        raise NotImplementedError

    def set_phase(self, phase: str) -> None:
        raise NotImplementedError

    def set_mode(self, mode_label: str) -> None:
        raise NotImplementedError

    def set_stash_label(self, stash_label: str) -> None:
        raise NotImplementedError

    def set_pages_label(self, pages_label: str) -> None:
        raise NotImplementedError

    def start_timer(self) -> None:
        raise NotImplementedError

    def add_event(self, message: str, *, style: str = "dim") -> None:
        raise NotImplementedError

    def update_item(self, current_label: str, item_label: str, outcome: str) -> None:
        raise NotImplementedError

    def update_activity(
        self, *, page: Optional[int] = None, retrying: bool = False
    ) -> None:
        pass


class NullScanProgress(ScanProgress):
    def start(self) -> None:
        return None

    def stop(self) -> None:
        return None

    def set_total(self, total: Optional[int]) -> None:
        return None

    def set_phase(self, phase: str) -> None:
        return None

    def set_mode(self, mode_label: str) -> None:
        return None

    def set_stash_label(self, stash_label: str) -> None:
        return None

    def set_pages_label(self, pages_label: str) -> None:
        return None

    def start_timer(self) -> None:
        return None

    def add_event(self, message: str, *, style: str = "dim") -> None:
        return None

    def update_item(self, current_label: str, item_label: str, outcome: str) -> None:
        return None
