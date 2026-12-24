"""
Tests for workers/plugin_polling_worker.py — RULE-T2 compliance.

Covers: import, instantiation, lifecycle (start/stop), in-process execution,
error emission for missing file, and error emission for broken plugin code.
"""
from __future__ import annotations

import textwrap
import time
import pytest
from PyQt6.QtWidgets import QApplication


# RULE-WIN4: track all workers; autouse fixture deletes them via deleteLater()
_created_workers: list = []


@pytest.fixture(autouse=True)
def _cleanup_workers():
    yield
    app = QApplication.instance()
    for w in _created_workers:
        try:
            if w.isRunning():
                w.stop()
                w.wait(60_000)  # deleting one that still runs ends the whole test process
        except RuntimeError:
            pass  # non-fatal — worker may already be gone
        try:
            w.deleteLater()
        except RuntimeError:
            pass  # non-fatal — already deleted
    if app:
        try:
            from PyQt6.QtCore import QCoreApplication, QEvent
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        except Exception:
            pass  # non-fatal — best-effort cleanup
        for _ in range(3):
            app.processEvents()
    _created_workers.clear()


# ── helpers ──────────────────────────────────────────────────────────────────


def _wait(condition, timeout=5.0, step=0.05) -> bool:
    """Poll condition, pumping Qt events on each iteration."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if condition():
            return True
        time.sleep(step)
    return False


# ── import ────────────────────────────────────────────────────────────────────


def test_import():
    from workers.plugin_polling_worker import PluginPollingWorker  # noqa: F401


# ── lifecycle (start / stop) ─────────────────────────────────────────────────


def test_start_stop(tmp_path):
    """Worker must start, run, and stop cleanly without hanging."""
    plugin = tmp_path / "dummy_plugin.py"
    plugin.write_text(textwrap.dedent("""
        HARDWARE_NAME = "Dummy"
        HARDWARE_TYPE = "other"
        HARDWARE_IP   = "127.0.0.1"

        def get_info():
            return {"name": HARDWARE_NAME, "type": HARDWARE_TYPE, "ip": HARDWARE_IP}

        def get_status():
            return {"wan_ip": None, "uptime_sec": None, "download_mbps": None,
                    "upload_mbps": None, "signal_dbm": None, "connected_clients": 0,
                    "extra": {}}

        def get_clients():
            return []
    """))

    from workers.plugin_polling_worker import PluginPollingWorker

    worker = PluginPollingWorker(path=str(plugin), hw_type="other")
    _created_workers.append(worker)
    worker.start()
    assert _wait(lambda: worker.isRunning()), "worker did not start within 3 s"
    worker.stop()
    worker.wait(3000)
    assert not worker.isRunning(), "worker did not stop within 3 s"


# ── result emission ───────────────────────────────────────────────────────────


def test_result_emitted(tmp_path):
    """Worker emits result signal when plugin returns valid data."""
    plugin = tmp_path / "ok_plugin.py"
    plugin.write_text(textwrap.dedent("""
        HARDWARE_NAME = "OK"
        HARDWARE_TYPE = "other"
        HARDWARE_IP   = "127.0.0.1"

        def get_info():
            return {"name": "OK", "type": "other", "ip": "127.0.0.1"}

        def get_status():
            return {"wan_ip": "1.2.3.4", "uptime_sec": 100, "download_mbps": None,
                    "upload_mbps": None, "signal_dbm": None, "connected_clients": 2,
                    "extra": {}}

        def get_clients():
            return [{"ip": "10.0.0.2", "mac": "aa:bb:cc:dd:ee:ff", "hostname": "pc"}]
    """))

    from workers.plugin_polling_worker import PluginPollingWorker

    received: list[dict] = []
    worker = PluginPollingWorker(path=str(plugin), hw_type="other")
    _created_workers.append(worker)
    worker.result.connect(received.append)
    worker.start()
    assert _wait(lambda: len(received) >= 1, timeout=5), "no result emitted within 5 s"
    worker.stop()
    worker.wait(3000)

    data = received[0]
    assert data["info"]["name"] == "OK"
    assert data["status"]["connected_clients"] == 2
    assert len(data["clients"]) == 1


# ── error emission — missing file ─────────────────────────────────────────────


def test_error_missing_file(tmp_path):
    """Worker emits error when the plugin file does not exist."""
    from workers.plugin_polling_worker import PluginPollingWorker

    errors: list[str] = []
    worker = PluginPollingWorker(path=str(tmp_path / "nonexistent.py"), hw_type="other")
    _created_workers.append(worker)
    worker.error.connect(errors.append)
    worker.start()
    assert _wait(lambda: len(errors) >= 1, timeout=5), "no error emitted within 5 s"
    worker.stop()
    worker.wait(3000)
    assert "not found" in errors[0].lower() or "nonexistent" in errors[0].lower()


# ── error emission — broken plugin ────────────────────────────────────────────


def test_error_broken_plugin(tmp_path):
    """Worker emits error when get_status() raises an unhandled exception."""
    plugin = tmp_path / "broken_plugin.py"
    plugin.write_text(textwrap.dedent("""
        HARDWARE_NAME = "Broken"
        HARDWARE_TYPE = "other"
        HARDWARE_IP   = "127.0.0.1"

        def get_info():
            return {"name": "Broken", "type": "other", "ip": "127.0.0.1"}

        def get_status():
            raise RuntimeError("deliberate test failure")

        def get_clients():
            return []
    """))

    from workers.plugin_polling_worker import PluginPollingWorker

    errors: list[str] = []
    worker = PluginPollingWorker(path=str(plugin), hw_type="other")
    _created_workers.append(worker)
    worker.error.connect(errors.append)
    worker.start()
    assert _wait(lambda: len(errors) >= 1, timeout=5), "no error emitted within 5 s"
    worker.stop()
    worker.wait(3000)
    assert "deliberate test failure" in errors[0]


# ── trigger_now ───────────────────────────────────────────────────────────────


def test_trigger_now_delivers_result_quickly(tmp_path):
    """trigger_now() wakes the worker immediately without waiting the full interval."""
    plugin = tmp_path / "fast_plugin.py"
    plugin.write_text(textwrap.dedent("""
        HARDWARE_NAME = "Fast"
        HARDWARE_TYPE = "other"
        HARDWARE_IP   = "127.0.0.1"

        def get_info():
            return {"name": "Fast", "type": "other", "ip": "127.0.0.1"}

        def get_status():
            return {"wan_ip": None, "uptime_sec": None, "download_mbps": None,
                    "upload_mbps": None, "signal_dbm": None, "connected_clients": 0,
                    "extra": {}}

        def get_clients():
            return []
    """))

    from workers.plugin_polling_worker import PluginPollingWorker

    received: list[dict] = []
    # Use a 3600-s interval so the worker would never self-trigger in the test
    worker = PluginPollingWorker(path=str(plugin), hw_type="other")
    _created_workers.append(worker)
    worker._interval_s = 3600
    worker.result.connect(received.append)
    worker.start()
    assert _wait(lambda: len(received) >= 1, timeout=5), "initial poll did not fire"
    before = len(received)
    worker.trigger_now()
    assert _wait(lambda: len(received) > before, timeout=5), "trigger_now did not fire"
    worker.stop()
    worker.wait(3000)


# ── stop() during a poll ─────────────────────────────────────────────────────


def test_stop_during_a_deco_poll_ends_it_at_the_next_request(tmp_path, monkeypatch):
    """The worker outlasted the 3 s shutdown drain (netsentinel_shutdown.log, 2026-12-15 21:45:05
    and 2026-12-16 00:54:23): stop was only seen between whole plugin calls, and one Deco
    get_status() is a login plus a request per mesh node, about 8 s.
    """
    import sys
    import types
    from pathlib import Path

    import keyring
    from workers.plugin_polling_worker import PluginPollingWorker

    requests_made: list[str] = []

    class _SlowDeco:
        _stok = "x"

        def __init__(self, *a, **k):
            pass

        def authorize(self):
            pass

        def request(self, path, payload):
            requests_made.append(path)
            time.sleep(0.2)
            if "device_list" in path:
                return {"device_list": [{"mac": f"aa-bb-cc-00-00-{n:02x}", "nickname": f"n{n}"}
                                        for n in range(30)]}
            return {"client_list": []}

    monkeypatch.setitem(sys.modules, "tplinkrouterc6u",
                        types.SimpleNamespace(TPLinkDecoClient=_SlowDeco))
    monkeypatch.setattr(keyring, "get_password", lambda *a: "pw")

    plugin = Path(__file__).resolve().parents[1] / "plugins" / "deco_plugin.py"
    worker = PluginPollingWorker(path=str(plugin), hw_type="router", instance_id="iid",
                                 instance_ip="192.0.2.1")
    _created_workers.append(worker)
    results: list[dict] = []
    worker.result.connect(results.append)
    worker.start()
    assert _wait(lambda: len(requests_made) >= 3), "the poll never reached the per-node requests"
    worker.stop()
    stopped = worker.wait(1500)
    worker.wait(10_000)     # never leave a live QThread for the cleanup to destroy
    assert stopped, "still polling 1.5 s after stop(); the whole poll takes 6 s"
    assert len(requests_made) < 10
    assert results == [], "a poll cut short must not be reported as a result"
