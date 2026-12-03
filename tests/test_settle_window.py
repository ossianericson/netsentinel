"""Settle window after a change (item 9) — reuses Maintenance Windows."""
from __future__ import annotations

import json

import pytest

from modules import settle_window as sw
from modules.maintenance_window import MaintenanceWindow, MaintenanceWindowManager


def test_import():
    assert callable(sw.make_settle_window)


def test_settle_window_is_a_fifteen_minute_all_hosts_maintenance_window():
    w = sw.make_settle_window("switched DNS", now=1000)
    assert isinstance(w, MaintenanceWindow)
    assert (w.start_ts, w.end_ts) == (1000, 1000 + 15 * 60)
    assert w.hosts == [] and w.active
    assert w.label == "Settling after a change: switched DNS"


def test_settle_window_suppresses_alerts_like_any_maintenance_window(monkeypatch):
    mgr = MaintenanceWindowManager()
    import time
    mgr.add_window(sw.make_settle_window(now=time.time()))
    assert mgr.is_suppressed("192.168.68.1") is not None


def test_overlap_finds_the_window_covering_a_run():
    windows = [sw.make_settle_window(now=1000)]
    assert sw.settle_window_for(windows, 1100) is windows[0]           # inside
    assert sw.settle_window_for(windows, 800, 1050) is windows[0]      # run started before
    assert sw.settle_window_for(windows, 1000 + 15 * 60 + 1) is None   # after


def test_ordinary_maintenance_windows_do_not_grey_results():
    other = MaintenanceWindow(label="Router firmware upgrade", start_ts=1000, end_ts=5000)
    assert sw.settle_window_for([other], 1100) is None


def test_disabled_settle_window_is_ignored():
    w = sw.make_settle_window(now=1000)
    w.active = False
    assert sw.settle_window_for([w], 1100) is None


# ── What's Wrong? page ───────────────────────────────────────────────────────

try:
    from PyQt6.QtWidgets import QApplication
except ImportError:  # pragma: no cover
    QApplication = None


@pytest.fixture
def page(qt_app, monkeypatch):
    from ui.pages import diagnosis_page as dp
    from ui.pages import maintenance_page as mp
    monkeypatch.setattr(dp, "_save_diag_history", lambda result, **kw: None)
    # Never write the developer's real maintenance windows (item 12).
    saved: list = []
    monkeypatch.setattr(mp, "persist_windows", lambda manager: saved.append(manager.to_json()))
    p = dp.DiagnosisPage()
    mgr = MaintenanceWindowManager()
    p.set_maintenance_manager(mgr)
    p._saved_windows = saved
    yield p, mgr
    p.deleteLater()
    for _ in range(3):
        QApplication.instance().processEvents()


def test_changed_a_setting_button_creates_a_persisted_settle_window(page):
    p, mgr = page
    assert not p._settle_btn.isHidden()
    p._settle_btn.click()
    windows = mgr.get_windows()
    assert len(windows) == 1 and windows[0].label.startswith(sw.SETTLE_LABEL)
    assert [d["id"] for d in json.loads(p._saved_windows[-1])] == [windows[0].id]
    assert "Settling" in p._settle_btn.text()               # shows it is running


def test_maintenance_page_saves_through_the_same_helper(monkeypatch, qt_app):
    from ui.pages import maintenance_page as mp
    calls = []
    monkeypatch.setattr(mp, "persist_windows", lambda manager: calls.append(manager))
    page = mp.MaintenancePage.__new__(mp.MaintenancePage)
    page._manager = MaintenanceWindowManager()
    mp.MaintenancePage._save(page)
    assert calls == [page._manager]


def test_results_inside_a_settle_window_are_greyed(page):
    from modules.root_cause_correlator import correlate
    p, mgr = page
    p._settle_btn.click()
    p._run_started_ts = mgr.get_windows()[0].start_ts + 60
    p._show_result(correlate())
    assert not p._settle_banner.isHidden()
    assert "Settling" in p._settle_banner.text()
    assert p._results_dimmed()


def test_results_outside_a_settle_window_are_normal(page):
    from modules.root_cause_correlator import correlate
    p, _mgr = page
    p._run_started_ts = 1000.0
    p._show_result(correlate())
    assert p._settle_banner.isHidden()
    assert not p._results_dimmed()


def test_history_entry_records_settling(page, monkeypatch):
    from ui.pages import diagnosis_page as dp
    from modules.root_cause_correlator import correlate
    p, mgr = page
    seen = {}
    monkeypatch.setattr(dp, "_save_diag_history", lambda result, **kw: seen.update(kw))
    p._settle_btn.click()
    p._run_started_ts = mgr.get_windows()[0].start_ts + 60
    p._show_result(correlate())
    assert seen.get("settling") is True


def test_button_text_returns_to_normal_once_the_window_has_ended(page):
    p, mgr = page
    p._settle_btn.click()
    assert "Settling" in p._settle_btn.text()
    mgr.get_windows()[0].end_ts = 1000            # long over
    p._reset()                                     # back to the symptom picker
    assert p._settle_btn.text() == "I just changed a setting"
