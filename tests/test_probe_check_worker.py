"""Tests for workers/probe_check_worker.py — "Test these targets" off the GUI thread (RULE-T2)."""
import time

import pytest

try:
    from PyQt6.QtWidgets import QApplication
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)

from modules.probe_check import TargetCheck
from modules.probe_settings import DEFAULTS


def _cleanup(w):
    app = QApplication.instance()
    try:
        w.deleteLater()
    except RuntimeError:
        pass  # non-fatal — already deleted
    if app:
        for _ in range(3):
            app.processEvents()


def test_import():
    from workers.probe_check_worker import ProbeCheckWorker  # noqa: F401


def test_start_stop_lifecycle(monkeypatch):
    """Worker must stop within 3 s (RULE-T2). The probes are stubbed: no packets."""
    from workers.probe_check_worker import ProbeCheckWorker
    monkeypatch.setattr("modules.probe_check.check_targets",
                        lambda settings: time.sleep(0.5) or [])
    w = ProbeCheckWorker(DEFAULTS)
    assert not w.isRunning()
    w.start()
    time.sleep(0.1)
    w.stop()
    assert w.wait(3000), "ProbeCheckWorker did not stop within 3 s"
    assert not w.isRunning()
    _cleanup(w)


def test_emits_the_checks_for_the_settings_it_was_given(monkeypatch):
    from workers.probe_check_worker import ProbeCheckWorker
    seen = []
    row = TargetCheck(field="ping_hosts", target="8.8.8.8", ok=False, ms=-1.0,
                      reason="No answer from this network")
    monkeypatch.setattr("modules.probe_check.check_targets",
                        lambda settings: seen.append(settings) or [row])
    w = ProbeCheckWorker(DEFAULTS)
    got, errors = [], []
    w.result_ready.connect(got.append)
    w.error.connect(errors.append)
    w.start()
    assert w.wait(3000)
    QApplication.instance().processEvents()
    assert seen == [DEFAULTS]
    assert got == [[row]] and errors == []
    _cleanup(w)


def test_a_failure_reaches_the_error_signal(monkeypatch):
    from workers.probe_check_worker import ProbeCheckWorker

    def boom(settings):
        raise RuntimeError("probe pool failed")

    monkeypatch.setattr("modules.probe_check.check_targets", boom)
    w = ProbeCheckWorker(DEFAULTS)
    got, errors = [], []
    w.result_ready.connect(got.append)
    w.error.connect(errors.append)
    w.start()
    assert w.wait(3000)
    QApplication.instance().processEvents()
    assert got == [] and len(errors) == 1
    _cleanup(w)


# ── B3a: SystemDnsWorker reads the configured resolvers off the GUI thread ────

def test_system_dns_worker_start_stop_lifecycle(monkeypatch):
    from workers.probe_check_worker import SystemDnsWorker
    monkeypatch.setattr("modules.utils_net.get_network_info",
                        lambda: time.sleep(0.5) or {"dns_servers": []})
    w = SystemDnsWorker()
    w.start()
    time.sleep(0.1)
    w.stop()
    assert w.wait(3000), "SystemDnsWorker did not stop within 3 s"
    assert not w.isRunning()
    _cleanup(w)


def test_system_dns_worker_emits_the_ipv4_resolvers(monkeypatch):
    from workers.probe_check_worker import SystemDnsWorker
    monkeypatch.setattr("modules.utils_net.get_network_info",
                        lambda: {"dns_servers": ["192.168.68.1", "fe80::1", "192.168.68.1"]})
    w = SystemDnsWorker()
    got, errors = [], []
    w.result_ready.connect(got.append)
    w.error.connect(errors.append)
    w.start()
    assert w.wait(3000)
    QApplication.instance().processEvents()
    assert got == [["192.168.68.1"]] and errors == []
    _cleanup(w)
