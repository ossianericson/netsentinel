"""
LldpWorker — QThread wrapper for modules.lldp_scanner.scan_lldp_neighbors.

Emits:
  result_ready(list)  — list[LldpNeighbor], always fired (empty on no frames)
  error(str)          — human-readable message for hard failures
  progress(str)       — status updates every ~3 s during the sniff window

"No LLDP frames seen" is a non-error result (empty list, no error signal).
"""
from __future__ import annotations

import logging
import threading

from PyQt6.QtCore import pyqtSignal

from workers.base_worker import BaseWorker

log = logging.getLogger(__name__)


class LldpWorker(BaseWorker):
    """Background LLDP neighbor discovery worker."""

    result_ready = pyqtSignal(list)   # list[LldpNeighbor]
    # error(str) and progress(str) are inherited from BaseWorker.

    # total sniff duration; worker emits progress every _SLICE_S seconds
    _TOTAL_S = 15
    _SLICE_S = 3

    def __init__(
        self,
        iface: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._iface = iface
        self._stop_event = threading.Event()

    def request_stop(self) -> None:
        """Also while it listens, not only between two waits (RULE-SHUT1)."""
        self._stop_event.set()
        super().request_stop()

    def work(self) -> None:
        from modules.capture import has_rights
        from modules.lldp_scanner import scan_lldp_neighbors

        if not has_rights():
            self.progress.emit(
                "LLDP: admin privileges required — listening skipped. "
                "Run as administrator to discover managed switches."
            )
            self.result_ready.emit([])
            return

        try:
            neighbors = scan_lldp_neighbors(
                iface=self._iface,
                timeout=self._TOTAL_S,
                progress_cb=self.progress.emit,
                stop=self._stop_event,
            )
            self.result_ready.emit(neighbors)
        except Exception as exc:
            log.exception("LldpWorker: unexpected error on %s", self._iface)
            self.error.emit(
                f"LLDP discovery failed on {self._iface}: {exc}.\n"
                "Check that Npcap is installed and try running as administrator."
            )
            self.result_ready.emit([])
