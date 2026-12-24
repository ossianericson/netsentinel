"""Makes the status report as a PDF, away from the window's own thread.

Edge or Chrome prints it, which takes two to four seconds, and up to 30 for each browser that does
not answer. Until v2.9.0 the whole window stood still for it.
"""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import pyqtSignal

from modules import report_exporter, report_scheduler
from workers.base_worker import BaseWorker


class ReportPdfWorker(BaseWorker):
    """One report, one file. Either ``saved`` (its path) or ``failed`` (the exception) comes, once."""

    saved = pyqtSignal(str)
    failed = pyqtSignal(object)

    def __init__(self, store, path: str, parent=None) -> None:
        super().__init__(parent)
        self._store = store
        self._path = path

    def work(self) -> None:
        try:
            report_exporter.save_pdf_report(
                Path(self._path), html_content=report_scheduler.generate_status_report(self._store))
        except Exception as exc:
            self.failed.emit(exc)
        else:
            self.saved.emit(self._path)
