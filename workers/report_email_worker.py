"""Sends the weekly report by e-mail, away from the window's own thread.

A mail server that is slow, or does not answer at all, takes its time at every step (connect,
encrypt, sign in, send). Until v2.9.0 the whole window stood still for it.
"""
from __future__ import annotations

from PyQt6.QtCore import pyqtSignal

from modules.digest_builder import build_digest_html
from modules.notification_channels import send_plain_email
from workers.base_worker import BaseWorker


class ReportEmailWorker(BaseWorker):
    """One report, one mail. Either ``sent`` or ``failed`` (the exception) comes, once."""

    sent = pyqtSignal()
    failed = pyqtSignal(object)

    def __init__(self, channel, store, parent=None) -> None:
        super().__init__(parent)
        self._channel = channel
        self._store = store

    def work(self) -> None:
        try:
            if send_plain_email(self._channel, "NetSentinel Weekly Report",
                                build_digest_html(self._store),
                                subtype="html", on_err=self.failed.emit):
                self.sent.emit()
        except Exception as exc:
            self.failed.emit(exc)
