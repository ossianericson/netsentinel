"""
ReenrichWorker — startup device re-enrichment off the GUI thread (R5 item 2, RULE 4).

``modules.device_reenrichment.reenrich_known_devices()`` runs once per generation
marker at startup. With online vendor lookups on (the default), every MAC that misses
the local OUI table is a blocking HTTP call (5 s timeout, 1.2 s spacing), so on the GUI
thread one pass over a large inventory froze startup.

``app.py`` builds the job, reading every QSettings value on the GUI thread first, and
passes it in. The job receives ``should_stop`` and checks it between rows, so closing
the app does not wait for the whole inventory; a stopped pass runs again next startup.
"""
from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import pyqtSignal

from workers.base_worker import BaseWorker


class ReenrichWorker(BaseWorker):
    """One-shot QThread that runs a re-enrichment job; emits the job's result."""

    result_ready = pyqtSignal(object)   # modules.device_reenrichment.ReenrichmentResult

    def __init__(self, job: Callable[[Callable[[], bool]], object], parent=None) -> None:
        super().__init__(parent)
        self._job = job

    def work(self) -> None:
        result = self._job(self._should_stop)
        self.result_ready.emit(result)
