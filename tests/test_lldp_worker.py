"""Tests for workers/lldp_worker.py (RULE-T2)."""
import pytest

try:
    from PyQt6.QtWidgets import QApplication
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)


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
    from workers.lldp_worker import LldpWorker  # noqa: F401


def test_instantiation():
    from workers.lldp_worker import LldpWorker
    w = LldpWorker(iface="eth0")
    assert not w.isRunning()
    _cleanup(w)


def test_signals_exist():
    from workers.lldp_worker import LldpWorker
    w = LldpWorker(iface="eth0")
    assert hasattr(w, "result_ready")
    assert hasattr(w, "error")
    assert hasattr(w, "progress")
    _cleanup(w)


def test_start_stop_lifecycle(monkeypatch):
    """LldpWorker exits immediately without admin; must complete within 5 s."""
    monkeypatch.setattr("modules.utils.is_admin", lambda: False)     # with it, it listens for 15 s
    from workers.lldp_worker import LldpWorker
    results = []
    errors = []
    w = LldpWorker(iface="eth0")
    w.result_ready.connect(results.append)
    w.error.connect(errors.append)
    w.start()
    # Worker exits quickly if not admin (emits result_ready([]) and returns)
    finished = w.wait(5000)
    assert finished, "LldpWorker did not finish within 5 s"
    assert not w.isRunning()
    _cleanup(w)
    # Without admin rights the worker emits result_ready([]) and exits cleanly.


def test_a_stop_is_heard_while_it_listens(monkeypatch):
    """It listens for 15 seconds. Closing the app must not wait for that (RULE-SHUT1)."""
    import time

    from modules import capture
    from workers.lldp_worker import LldpWorker

    def listen(stop, _report):
        stop.wait(20)
        return {"frames": 0}
    monkeypatch.setattr(capture, "has_rights", lambda: True)
    monkeypatch.setattr(capture, "missing", lambda: "")
    monkeypatch.setattr(capture.net_helper, "in_use", lambda: False)
    monkeypatch.setattr(capture.ops, "prepare", lambda _op, _args: listen)
    w = LldpWorker()
    w.start()
    time.sleep(0.4)
    assert w.isRunning()
    begin = time.monotonic()
    w.stop()
    assert w.wait(5000) and time.monotonic() - begin < 1.5
    _cleanup(w)
