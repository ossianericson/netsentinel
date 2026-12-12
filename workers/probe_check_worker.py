"""
ProbeCheckWorker — QThread wrapper for probe_check.check_targets() (Probe Targets audit B1);
SystemDnsWorker reads this network's DNS servers for the same card (audit B3a).

The Probe Targets card starts one of these when the user clicks "Test these targets",
with the form's unsaved values; the card shows one row per target from the result.

Signals
-------
result_ready(list) — list of probe_check.TargetCheck, in card order
error(str)         — inherited from BaseWorker

Usage
-----
    worker = ProbeCheckWorker(settings)
    worker.result_ready.connect(card.on_probe_check_result)
    worker.start()
"""

from __future__ import annotations

from PyQt6.QtCore import QSettings, pyqtSignal

from workers.base_worker import BaseWorker


def probe_reachability_hint_on() -> bool:
    """RULE-EXP1 flag ``experimental/probe_reachability_hint`` (default on), Probe
    Targets audit B2. One reader for app.py, the Root Cause page, What's Wrong? and the
    Network Logger; read it on the GUI thread, before a worker starts.
    """
    from modules.probe_reachability import FLAG_DEFAULT, FLAG_KEY
    return QSettings("NetSentinel", "NetSentinel").value(FLAG_KEY, FLAG_DEFAULT, type=bool)


class ProbeCheckWorker(BaseWorker):
    """One-shot QThread that probes every tested target of a ProbeSettings profile."""

    result_ready = pyqtSignal(list)   # list of TargetCheck

    def __init__(self, settings, parent=None) -> None:
        super().__init__(parent)
        self._settings = settings

    def work(self) -> None:
        from modules import probe_check
        results = probe_check.check_targets(self._settings)
        if not self._should_stop():
            self.result_ready.emit(results)


class SystemDnsWorker(BaseWorker):
    """One-shot QThread for "Use this network's DNS servers" (audit B3a): reads the
    configured resolvers (``utils_net.get_network_info()`` — registry on Windows,
    RULE-WIN1) and emits them filtered by ``probe_check.system_dns_servers``."""

    result_ready = pyqtSignal(list)   # list of IPv4 address strings, maybe empty

    def work(self) -> None:
        from modules import probe_check, utils_net
        servers = probe_check.system_dns_servers(utils_net.get_network_info())
        if not self._should_stop():
            self.result_ready.emit(servers)
