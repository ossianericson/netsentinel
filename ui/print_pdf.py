"""
A PDF by the web engine that NetSentinel brings along for its maps, on Linux.

Elsewhere Edge or Chrome prints it (modules/report_pdf.py). A stock Ubuntu has only Firefox, which cannot print without
a window, and a snap may not start another program's browser at all.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QMarginsF, QObject, QTemporaryDir, QTimer, QUrl
from PyQt6.QtGui import QPageLayout, QPageSize

from modules.utils_platform import web_engine_refuses_root

_log = logging.getLogger(__name__)

_LONGEST_MS = 60_000
_MARGIN_MM = 10


def can_print() -> bool:
    if not sys.platform.startswith("linux") or web_engine_refuses_root():
        return False
    try:
        from PyQt6.QtWebEngineCore import QWebEnginePage  # noqa: F401
    except ImportError:
        return False
    return True


class _Printing(QObject):
    """One file. Its end is told once, whatever happens."""

    def __init__(self, html: str, path: str, done: Callable[[bool], None], parent: QObject) -> None:
        super().__init__(parent)
        from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
        self._path, self._done, self._over = path, done, False
        # From a file: a page that is handed over as text may only have 2 MB. The folder goes away with this object.
        self._folder = QTemporaryDir()
        source = Path(self._folder.path()) / "report.html"
        try:
            source.write_text(html, encoding="utf-8")
        except OSError as exc:
            _log.warning("no room for the report to print: %s", exc)
            QTimer.singleShot(0, self._give_up)
            return
        self._page = QWebEnginePage(self)
        settings = self._page.settings()
        assert settings is not None
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, False)
        self._page.loadFinished.connect(self._loaded)
        self._page.pdfPrintingFinished.connect(lambda _path, ok: self._end(ok))
        self._page.renderProcessTerminated.connect(lambda *_how: self._end(False))
        QTimer.singleShot(_LONGEST_MS, self._give_up)
        self._page.load(QUrl.fromLocalFile(str(source)))

    def _loaded(self, ok: bool) -> None:
        if not ok:
            self._end(False)
            return
        self._page.printToPdf(self._path, QPageLayout(
            QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait,
            QMarginsF(_MARGIN_MM, _MARGIN_MM, _MARGIN_MM, _MARGIN_MM), QPageLayout.Unit.Millimeter))

    def _give_up(self) -> None:
        self._end(False)

    def _end(self, ok: bool) -> None:
        if self._over:
            return
        self._over = True
        self._folder.remove()
        if not ok:
            _log.warning("the web engine could not print the report")
        self._done(ok)
        self.deleteLater()


def print_html(html: str, path: str, done: Callable[[bool], None], parent: QObject) -> None:
    """On the GUI thread. done(True) comes later, when the file is there."""
    _Printing(html, path, done, parent)
