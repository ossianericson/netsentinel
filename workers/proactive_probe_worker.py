"""
workers/proactive_probe_worker.py — generic interval-loop QThread for future
proactive background probes (Sprint 2 foundation).

Modeled on workers/report_scheduler_worker.py's interval-loop pattern, but
generalized over an injected probe callable so Sprints 3+ (e.g. scheduled
speed tests) share one worker implementation instead of each writing their
own timer loop.

Inert scaffolding as of Sprint 2 — nothing in app.py instantiates this yet.
"""
from __future__ import annotations

import time
from typing import Callable, Optional

from PyQt6.QtCore import QThread, pyqtSignal


_DEFAULT_INTERVAL_S = 3600  # 1 hour
_SUPPRESSED_RETRY_S = 600


class ProactiveProbeWorker(QThread):
    """
    Background QThread that calls an injected probe callable on a fixed interval.

    Signals
    -------
    probe_done(object)
        Emitted with whatever the probe callable returns.
    error(str)
        Emitted on any exception raised by the probe callable.
    """

    probe_done = pyqtSignal(object)
    error      = pyqtSignal(str)

    def __init__(
        self,
        probe: Callable[[], object],
        interval_s: int = _DEFAULT_INTERVAL_S,
        parent=None,
    ):
        super().__init__(parent)
        self._probe      = probe
        self._interval_s = interval_s
        self._running    = False
        self._stopping   = False
        self._force_now  = False
        self._maintenance_checker: Optional[Callable[[], bool]] = None

    # ── Public API ────────────────────────────────────────────────────────────

    def set_interval(self, interval_s: int) -> None:
        self._interval_s = interval_s

    def set_maintenance_checker(self, checker: Optional[Callable[[], bool]]) -> None:
        """
        Inject a callable() -> bool from the caller (e.g. a MaintenanceWindowManager
        quiet-hours lambda).  When set and it returns True, the probe is skipped
        entirely for that iteration — no probe_done, no error — mirroring
        AlertEngine.set_maintenance_checker's naming/pattern.
        Pass None to disable (probe always runs; this is the default).
        """
        self._maintenance_checker = checker

    def trigger_now(self) -> None:
        """Request an immediate probe run, bypassing the remaining wait."""
        self._force_now = True

    def stop(self) -> None:
        self._stopping = True
        self._running = False

    def is_stopping(self) -> bool:
        """True once stop() was called: a long probe polls this to end early (R6)."""
        return self._stopping

    # ── QThread run ───────────────────────────────────────────────────────────

    def run(self) -> None:
        self._running = True
        self._stopping = False
        while self._running:
            self._force_now = False
            suppressed = (
                self._maintenance_checker is not None and self._maintenance_checker()
            )
            if not suppressed:
                try:
                    result = self._probe()
                    if self._stopping:
                        break      # stopped mid-probe: the result is partial, not done
                    self.probe_done.emit(result)
                except Exception as exc:
                    if self._stopping:
                        break      # an error raised by the stop itself is not a failure
                    self.error.emit(str(exc))

            # Interruptible sleep — check every second for stop/force signals
            # A probe skipped by a maintenance window comes back soon after it, not a whole
            # interval later: a nightly window could hold a daily or weekly check off forever.
            wait_s = min(self._interval_s, _SUPPRESSED_RETRY_S) if suppressed else self._interval_s
            for _ in range(wait_s):
                if not self._running or self._force_now:
                    break
                time.sleep(1)
