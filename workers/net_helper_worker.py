"""
NetHelperWorker — starts the Linux helper after an administrator's password, off the GUI thread.

It waits for as long as the desktop's password window is open. What comes of it is told by
``modules.net_helper.on_change()``, to every page at once.
"""
from __future__ import annotations

from PyQt6.QtCore import pyqtSignal

from modules import net_helper
from workers.base_worker import BaseWorker


class NetHelperWorker(BaseWorker):
    answered = pyqtSignal(str)      # the new state: net_helper.READY, or what is still missing

    def work(self) -> None:
        self.answered.emit(net_helper.connect())

    def request_stop(self) -> None:
        """Closing the app closes the password window, too (RULE-SHUT1)."""
        super().request_stop()
        net_helper.close()
