"""
S1 (product-surface audit 2026-12-08) — a speed test that measured nothing is a failure,
not a 0 Mbps result.

The owner's 2026-10-01 test against PVDataNet returned 0.0 Mbps down and a 1,800,000 ms
ping. The page showed it as a result, ranked it "6th fastest" and averaged it in. Now it
is still saved, but the page shows FAILED with no numbers, lists it as "● Failed", leaves
it off the chart line and emits test_failed (red flyout dot) instead of test_completed.
"""
from __future__ import annotations

import time

import pytest

from modules.speed_tester_backends import SpeedTestResult
from ui.pages.speed_test_page import SpeedTestPage


def _pump():
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()


@pytest.fixture
def store(tmp_path):
    from modules.metric_store import MetricStore
    s = MetricStore(db_path=tmp_path / "speed.db")
    yield s
    s.close()


@pytest.fixture
def page(monkeypatch, store):
    monkeypatch.setattr(SpeedTestPage, "_fetch_servers", lambda self: None)
    p = SpeedTestPage(store=store)
    p.show()
    _pump()
    yield p
    try:
        p.deleteLater()
    except RuntimeError:
        pass  # non-fatal — widget may have already been destroyed
    _pump()


def _failed_result() -> SpeedTestResult:
    return SpeedTestResult(
        download_mbps=0.0, upload_mbps=0.11, ping_ms=1_800_000.0,
        server_name="PVDataNet", server_city="Stockholm", server_country="SE",
        backend="Ookla CLI",
    )


def _good_result() -> SpeedTestResult:
    return SpeedTestResult(
        download_mbps=214.6, upload_mbps=38.2, ping_ms=14.0,
        server_name="SUNET", server_city="Stockholm", server_country="SE",
        backend="Ookla CLI",
    )


def _status_cells(page, row=0):
    t = page._hist_table
    return {
        "ping": t.item(row, 3).text(),
        "down": t.item(row, 4).text(),
        "up": t.item(row, 5).text(),
        "status": t.item(row, t.columnCount() - 1).text(),
    }


def test_failed_live_result_is_shown_and_signalled_as_a_failure(page, store):
    completed, failed = [], []
    page.test_completed.connect(completed.append)
    page.test_failed.connect(failed.append)

    page._on_result_ready(_failed_result())

    assert completed == [], "a failure must not reach Home or the modem forwarder as a result"
    assert len(failed) == 1
    assert "Speed test failed: PVDataNet (Stockholm) stopped responding" in failed[0]
    assert "won’t count in your history or averages" in page._status_lbl.text()
    assert [lbl.text() for lbl in (page._lbl_ping, page._lbl_down, page._lbl_up)] == ["—"] * 3
    assert not page._comparison_lbl.isVisible()
    assert _status_cells(page) == {"ping": "timeout", "down": "—", "up": "—", "status": "● Failed"}


def test_failed_result_is_still_saved_but_filtered_from_history(page, store):
    page._on_result_ready(_failed_result())
    assert len(store.query_speed_test_history(hours=1.0, include_failed=True)) == 1
    assert store.query_speed_test_history(hours=1.0) == []


def test_good_live_result_is_unchanged(page):
    completed, failed = [], []
    page.test_completed.connect(completed.append)
    page.test_failed.connect(failed.append)

    page._on_result_ready(_good_result())

    assert len(completed) == 1 and failed == []
    cells = _status_cells(page)
    assert cells["status"] == "Ookla CLI"
    assert cells["down"].startswith("214.6")


def test_history_loaded_from_db_lists_failed_rows_as_failed(page, store):
    now = int(time.time())
    store.record_speed_test(215.0, 40.0, 14.0, "Telia", "Stockholm", "SE", ts=now - 300)
    store.record_speed_test(0.0, 0.11, 1_800_000.0, "PVDataNet", "Stockholm", "SE", ts=now - 200)
    store.record_speed_test(180.0, 35.0, 16.0, "Telia", "Stockholm", "SE", ts=now - 100)

    page._hist_table.setRowCount(0)
    page._load_history_from_db()

    assert page._hist_table.rowCount() == 3
    assert _status_cells(page, 1) == {"ping": "timeout", "down": "—", "up": "—",
                                      "status": "● Failed"}
    assert _status_cells(page, 0)["status"] == "Recorded"
    # the chart line runs through the two real tests only
    assert [round(pt[1], 1) for pt in page._hist_chart_pts] == [215.0, 180.0]
