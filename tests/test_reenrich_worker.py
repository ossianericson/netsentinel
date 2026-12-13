"""Tests for workers/reenrich_worker.py — startup device re-enrichment off the GUI thread
(R5 item 2, RULE-T2). With online vendor lookups on, each MAC that misses locally is a
blocking HTTP call (5 s timeout, 1.2 s spacing); on the GUI thread that froze startup."""
import threading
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
    from workers.reenrich_worker import ReenrichWorker  # noqa: F401


def test_start_stop_lifecycle():
    """Stop must end a long pass promptly: the job polls should_stop between rows."""
    from workers.reenrich_worker import ReenrichWorker

    def slow_pass(should_stop):
        for _ in range(100):           # 100 rows x 50 ms: 5 s if never stopped
            if should_stop():
                return "stopped"
            time.sleep(0.05)
        return "finished"

    w = ReenrichWorker(slow_pass)
    assert not w.isRunning()
    w.start()
    time.sleep(0.1)
    w.stop()
    assert w.wait(3000), "ReenrichWorker did not stop within 3 s"
    assert not w.isRunning()
    _cleanup(w)


def test_the_job_runs_off_the_gui_thread_and_its_result_is_emitted():
    from workers.reenrich_worker import ReenrichWorker
    threads = []

    def job(should_stop):
        threads.append(threading.get_ident())
        assert should_stop() is False
        return "result"

    w = ReenrichWorker(job)
    got, errors = [], []
    w.result_ready.connect(got.append)
    w.error.connect(errors.append)
    w.start()
    assert w.wait(3000)
    QApplication.instance().processEvents()
    assert threads and threads[0] != threading.get_ident()
    assert got == ["result"] and errors == []
    _cleanup(w)


def test_a_failure_reaches_the_error_signal():
    from workers.reenrich_worker import ReenrichWorker

    def boom(_should_stop):
        raise RuntimeError("database locked")

    w = ReenrichWorker(boom)
    got, errors = [], []
    w.result_ready.connect(got.append)
    w.error.connect(errors.append)
    w.start()
    assert w.wait(3000)
    QApplication.instance().processEvents()
    assert got == [] and len(errors) == 1
    _cleanup(w)
