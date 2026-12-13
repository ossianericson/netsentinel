"""Tests for workers/proactive_probe_worker.py (RULE-T2)."""
import time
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
    from workers.proactive_probe_worker import ProactiveProbeWorker  # noqa: F401


def test_instantiation():
    from workers.proactive_probe_worker import ProactiveProbeWorker
    w = ProactiveProbeWorker(probe=lambda: "ok")
    assert not w.isRunning()
    _cleanup(w)


def test_signals_exist():
    from workers.proactive_probe_worker import ProactiveProbeWorker
    w = ProactiveProbeWorker(probe=lambda: "ok")
    assert hasattr(w, "probe_done")
    assert hasattr(w, "error")
    _cleanup(w)


def test_start_stop_lifecycle():
    """Worker must stop within 3 s after stop() is called."""
    from workers.proactive_probe_worker import ProactiveProbeWorker
    w = ProactiveProbeWorker(probe=lambda: "ok", interval_s=60)
    w.start()
    time.sleep(0.3)
    w.stop()
    finished = w.wait(3000)
    assert finished, "ProactiveProbeWorker did not stop within 3 s"
    assert not w.isRunning()
    _cleanup(w)


def test_probe_done_emitted_with_probe_result():
    from workers.proactive_probe_worker import ProactiveProbeWorker
    results = []
    w = ProactiveProbeWorker(probe=lambda: {"value": 42}, interval_s=60)
    w.probe_done.connect(results.append)
    w.start()
    deadline = time.time() + 3
    app = QApplication.instance()
    while not results and time.time() < deadline:
        if app:
            app.processEvents()
        time.sleep(0.05)
    w.stop()
    w.wait(3000)
    assert results == [{"value": 42}]
    _cleanup(w)


def test_a_probe_can_see_the_stop_and_a_stopped_probe_is_not_reported():
    """R6 shutdown drain: the port-sweep probe could not see stop(), so it ran on past
    the 3 s close deadline. is_stopping() lets a long probe end early, and the result of
    a probe that ran into a stop is partial, so it must not be reported as done."""
    import threading
    from workers.proactive_probe_worker import ProactiveProbeWorker

    entered = threading.Event()
    holder: dict = {}

    def _probe():
        entered.set()
        while not holder["w"].is_stopping():
            time.sleep(0.01)
        return "partial"

    results, errors = [], []
    w = ProactiveProbeWorker(probe=_probe, interval_s=60)
    holder["w"] = w
    w.probe_done.connect(results.append)
    w.error.connect(errors.append)
    assert not w.is_stopping()
    w.start()
    assert entered.wait(3)
    assert not w.is_stopping()
    w.stop()
    assert w.wait(3000), "probe never saw the stop"
    app = QApplication.instance()
    for _ in range(5):
        app.processEvents()
    assert results == [] and errors == []
    _cleanup(w)


def test_error_emitted_when_probe_raises():
    from workers.proactive_probe_worker import ProactiveProbeWorker

    def _boom():
        raise RuntimeError("probe failed")

    errors = []
    w = ProactiveProbeWorker(probe=_boom, interval_s=60)
    w.error.connect(errors.append)
    w.start()
    deadline = time.time() + 3
    app = QApplication.instance()
    while not errors and time.time() < deadline:
        if app:
            app.processEvents()
        time.sleep(0.05)
    w.stop()
    w.wait(3000)
    assert errors == ["probe failed"]
    _cleanup(w)


def test_maintenance_checker_skips_probe_when_suppressed():
    """Sprint 5: set_maintenance_checker(lambda: True) must skip the probe call
    entirely — no probe_done, no error, counter never increments."""
    from workers.proactive_probe_worker import ProactiveProbeWorker

    counter = {"n": 0}

    def _probe():
        counter["n"] += 1
        return "ran"

    results = []
    errors = []
    w = ProactiveProbeWorker(probe=_probe, interval_s=60)
    w.set_maintenance_checker(lambda: True)  # always suppressed
    w.probe_done.connect(results.append)
    w.error.connect(errors.append)
    w.start()

    app = QApplication.instance()
    deadline = time.time() + 1.5
    while time.time() < deadline:
        if app:
            app.processEvents()
        time.sleep(0.05)

    w.stop()
    w.wait(3000)
    assert counter["n"] == 0, "probe was called despite an active maintenance checker"
    assert results == []
    assert errors == []
    _cleanup(w)


def test_maintenance_checker_none_runs_probe_normally():
    """Passing None (the default) must not change existing behaviour."""
    from workers.proactive_probe_worker import ProactiveProbeWorker

    results = []
    w = ProactiveProbeWorker(probe=lambda: "ok", interval_s=60)
    w.set_maintenance_checker(None)
    w.probe_done.connect(results.append)
    w.start()

    app = QApplication.instance()
    deadline = time.time() + 3
    while not results and time.time() < deadline:
        if app:
            app.processEvents()
        time.sleep(0.05)

    w.stop()
    w.wait(3000)
    assert results == ["ok"]
    _cleanup(w)


def test_instantiated_in_app_py_for_scheduled_speed_test():
    """Sprint 3 wires this worker in for scheduled speed tests (grep-verified)."""
    from pathlib import Path
    app_src = Path(__file__).resolve().parent.parent / "app.py"
    text = app_src.read_text(encoding="utf-8")
    assert "ProactiveProbeWorker(" in text
    assert "run_scheduled_speed_test" in text
