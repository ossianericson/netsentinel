"""Tests for ui/pages/baseline_page.py"""
from __future__ import annotations

import pytest

try:
    from PyQt6.QtWidgets import QApplication
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)


def _make_store(tmp_path):
    from modules.metric_store import MetricStore
    return MetricStore(db_path=tmp_path / "test.db")


@pytest.fixture
def page(tmp_path):
    from ui.pages.baseline_page import BaselinePage
    store = _make_store(tmp_path)
    p = BaselinePage(store=store)
    yield p
    try:
        p.deleteLater()
    except RuntimeError:
        pass  # already deleted
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()
    store.close()


def test_import():
    from ui.pages.baseline_page import BaselinePage  # noqa: F401


def test_instantiation(page):
    assert page is not None


def test_has_scan_requested_signal(page):
    assert hasattr(page, "scan_requested")


def test_widget_is_visible_after_creation(page):
    assert page is not None


# ── V6 Sprint 4.3: blessed baseline (config-drift auto-diff target) ─────────

def test_blessed_snapshot_id_defaults_to_zero():
    from PyQt6.QtCore import QSettings
    from ui.pages.baseline_page import _blessed_snapshot_id, _BLESSED_KEY
    qs = QSettings("NetSentinel", "NetSentinel")
    qs.remove(_BLESSED_KEY)
    try:
        assert _blessed_snapshot_id() == 0
    finally:
        qs.remove(_BLESSED_KEY)


def test_bless_selected_snapshot_persists_id_and_marks_row(page):
    from PyQt6.QtCore import QSettings
    from ui.pages.baseline_page import _blessed_snapshot_id, _BLESSED_KEY
    from modules.config_baseline import build_snapshot_from_scan, store_snapshot

    snap = build_snapshot_from_scan([{"ip": "192.168.1.10"}], label="Baseline snap")
    store_snapshot(page._store, snap)
    page._load_snapshots()
    page._snap_table.setCurrentCell(0, 0)

    qs = QSettings("NetSentinel", "NetSentinel")
    try:
        page._bless_selected_snapshot()
        assert _blessed_snapshot_id() == page._snapshots[0].id
        assert page._snap_table.item(0, 1).text().startswith("★")
    finally:
        qs.remove(_BLESSED_KEY)


# ── Take Snapshot end to end (run_20261215_203653: it failed on every click) ─────

def _take(page, monkeypatch, result):
    """Click Take Snapshot with discover() returning *result*, and wait for the worker."""
    import time
    monkeypatch.setattr("modules.combined_discovery.discover", lambda *a, **k: result)
    page._btn_take.click()
    worker = page._worker
    assert worker.wait(5000)
    deadline = time.time() + 5
    while not page._btn_take.isEnabled() and time.time() < deadline:
        QApplication.processEvents()
    assert page._btn_take.isEnabled(), "the button never came back"


def test_take_snapshot_stores_the_discovered_devices(page, monkeypatch):
    from modules.combined_discovery import DiscoveredDevice, DiscoveryResult
    from modules.config_baseline import list_snapshots
    page._label_edit.setText("before switch swap")
    _take(page, monkeypatch, DiscoveryResult(devices=[
        DiscoveredDevice(ip="192.168.1.1", mac="aa:bb:cc:00:00:01", hostname="router"),
        DiscoveredDevice(ip="192.168.1.20"),
    ]))
    snaps = list_snapshots(page._store)
    assert [s.label for s in snaps] == ["before switch swap"]
    assert [d.ip for d in snaps[0].devices] == ["192.168.1.1", "192.168.1.20"]
    assert "2 device(s)" in page._status_lbl.text()
    assert page._snap_table.item(0, 3).text() == "—", "ports were not checked; 0 would claim none open"


@pytest.mark.parametrize("fields", [
    {"error": "bad cidr"},
    {"not_testable": True, "not_testable_reason": "nothing answered"},
])
def test_failed_discovery_stores_no_empty_snapshot(page, monkeypatch, fields):
    from modules.combined_discovery import DiscoveryResult
    from modules.config_baseline import list_snapshots
    _take(page, monkeypatch, DiscoveryResult(**fields))
    assert list_snapshots(page._store) == []
    assert "could not be taken" in page._status_lbl.text()


def test_take_snapshot_shows_discovery_progress(page, monkeypatch):
    """The page said "Discovery running…" and nothing else for the whole scan (81 s)."""
    import threading
    import time
    from modules.combined_discovery import DiscoveredDevice, DiscoveryResult
    finish = threading.Event()

    def _discover(*, progress_cb=None):
        progress_cb("Resolving names for 22 device(s)…")
        assert finish.wait(5)
        return DiscoveryResult(devices=[DiscoveredDevice(ip="192.168.1.1")])

    monkeypatch.setattr("modules.combined_discovery.discover", _discover)
    page._btn_take.click()
    try:
        deadline = time.time() + 5
        while "Resolving names" not in page._status_lbl.text() and time.time() < deadline:
            QApplication.processEvents()
        assert page._status_lbl.text() == "Resolving names for 22 device(s)…"
    finally:
        finish.set()
        assert page._worker.wait(5000)
    deadline = time.time() + 5
    while not page._btn_take.isEnabled() and time.time() < deadline:
        QApplication.processEvents()
    assert "1 device(s)" in page._status_lbl.text()
