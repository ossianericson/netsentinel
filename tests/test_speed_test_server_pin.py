"""
3d (S2, product-surface audit 2026-12-08) — the Speed Test page says which server tests
run against, never falls back silently, and compares like with like (RULE-T7).

Owner decisions: no auto-pin (a click on a server pins it); "● Pinned: <server>, <city>
[Unpin]"; a pinned server missing from the fetched list is said so and still used (as
scheduled tests already do); hollow history markers for tests on another server than
the pinned one (else the most tested); hover shows the server; rank, average and the
drop check use the same server once it has enough tests.
"""
from __future__ import annotations

import time
from unittest.mock import MagicMock

import pytest
from PyQt6.QtCore import QSettings, Qt

from modules.speed_tester_backends import SpeedTestResult
from ui.pages.speed_test_page import SpeedTestPage, _hist_point_tooltip

_KEYS = ("preferred_server_id", "preferred_server_name", "preferred_server_city",
         "preferred_location")

_TELIA = {"id": "1001", "name": "Telia Sweden AB", "city": "Stockholm", "country": "Sweden",
          "host": "telia.example:8080", "latency_ms": 4.0}
_TELENOR = {"id": "34441", "name": "Telenor AB", "city": "Stockholm", "country": "Sweden",
            "host": "telenor.example:8080", "latency_ms": 5.0}


def _pump():
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()


def _qs():
    return QSettings("NetSentinel", "NetSentinel")


def _clear_pin():
    qs = _qs()
    for k in _KEYS:
        qs.remove(f"speed_test/{k}")


def _pin(server_id, name="", city=""):
    qs = _qs()
    qs.setValue("speed_test/preferred_server_id", server_id)
    if name:
        qs.setValue("speed_test/preferred_server_name", name)
        qs.setValue("speed_test/preferred_server_city", city)


@pytest.fixture
def store(tmp_path):
    from modules.metric_store import MetricStore
    s = MetricStore(db_path=tmp_path / "speed.db")
    yield s
    s.close()


@pytest.fixture
def make_page(monkeypatch, store):
    monkeypatch.setattr(SpeedTestPage, "_fetch_servers", lambda self: None)
    pages = []

    def _make():
        p = SpeedTestPage(store=store)
        p.show()
        _pump()
        pages.append(p)
        return p

    _clear_pin()
    yield _make
    for p in pages:
        p._test_worker = None
        try:
            p.deleteLater()
        except RuntimeError:
            pass  # non-fatal — widget may have already been destroyed
    _pump()
    _clear_pin()


def _current_id(page):
    item = page._server_list.currentItem()
    return item.data(Qt.ItemDataRole.UserRole) if item else None


def test_a_pinned_server_in_the_list_is_selected_and_named(make_page):
    _pin("34441")                          # the owner's pin predates 3d: no name saved
    page = make_page()
    page._on_servers_ready([_TELIA, _TELENOR])

    assert _current_id(page) == "34441"
    assert page._selected_server_id == "34441"
    assert page._pin_dot.text() == "●"
    assert page._pin_lbl.text() == "Pinned: Telenor AB, Stockholm"
    assert page._btn_unpin.isVisible()
    assert _qs().value("speed_test/preferred_server_name") == "Telenor AB"   # filled in


def test_a_pinned_server_missing_from_the_list_is_said_so_and_still_tested(make_page, monkeypatch):
    _pin("34441", "Telenor AB", "Stockholm")
    page = make_page()
    page._on_servers_ready([_TELIA])

    assert page._server_list.currentItem() is None, "row 0 must not stand in silently"
    assert page._pin_lbl.text() == ("Pinned: Telenor AB, Stockholm — not in today's nearby "
                                    "list. Tests still use it.")
    worker_cls = MagicMock()
    monkeypatch.setattr("workers.speed_test_worker.SpeedTestWorker", worker_cls)
    page.start_test()
    assert worker_cls.call_args.kwargs["server_id"] == "34441"


def test_unpinned_uses_the_fastest_server_without_saving_it(make_page):
    page = make_page()
    page._on_servers_ready([_TELIA, _TELENOR])

    assert _current_id(page) == "1001"
    assert page._pin_dot.text() == "○"
    assert page._pin_lbl.text() == ("Not pinned — tests use the fastest nearby server. "
                                    "Click a server to pin it.")
    assert not page._btn_unpin.isVisible()
    assert _qs().value("speed_test/preferred_server_id") is None


def test_a_click_on_a_server_pins_it(make_page):
    page = make_page()
    page._on_servers_ready([_TELIA, _TELENOR])
    page._server_list.setCurrentRow(1)

    qs = _qs()
    assert qs.value("speed_test/preferred_server_id") == "34441"
    assert qs.value("speed_test/preferred_server_name") == "Telenor AB"
    assert qs.value("speed_test/preferred_server_city") == "Stockholm"
    assert page._pin_lbl.text() == "Pinned: Telenor AB, Stockholm"


def test_unpin_forgets_the_pin_and_goes_back_to_the_fastest(make_page):
    _pin("34441", "Telenor AB", "Stockholm")
    page = make_page()
    page._on_servers_ready([_TELIA, _TELENOR])
    page._btn_unpin.click()

    qs = _qs()
    for k in ("preferred_server_id", "preferred_server_name", "preferred_server_city"):
        assert qs.value(f"speed_test/{k}") is None
    assert _current_id(page) == "1001"
    assert page._selected_server_id == "1001"
    assert page._pin_lbl.text().startswith("Not pinned")
    assert not page._btn_unpin.isVisible()


def _record(store, server, mbps_list, start):
    for i, mbps in enumerate(mbps_list):
        store.record_speed_test(mbps, 40.0, 12.0, server, "Stockholm", "SE", ts=start + i * 60)


def test_history_chart_draws_other_servers_hollow(make_page, store):
    now = int(time.time())
    _record(store, "Telenor AB", [100.0, 104.0, 98.0], now - 3600)
    _record(store, "Telia Sweden AB", [400.0, 410.0], now - 1800)
    page = make_page()

    page._refresh_history_chart()
    assert page._hist_chart_hollow == 2          # Telenor is the most tested

    page._pinned_server_name = "Telia Sweden AB"
    page._refresh_history_chart()
    assert page._hist_chart_hollow == 3          # the pinned server wins


def test_hovering_a_point_shows_its_server():
    import datetime as dt
    p = MagicMock(server_name="Telenor AB", server_city="Stockholm", ping_ms=12.0)
    text = _hist_point_tooltip(dt.datetime(2026, 12, 8, 21, 5), 100.4, 40.2, p)
    assert text.splitlines()[-1] == "Server: Telenor AB, Stockholm"


def test_a_normal_result_on_a_slower_server_is_not_a_drop(make_page, store):
    """95 Mbps on Telenor, whose usual is ~100, is not the 62 % drop it would be against
    every server (median ~250)."""
    now = int(time.time())
    _record(store, "Telenor AB", [101.0, 99.0, 102.0, 100.0], now - 7200)
    _record(store, "Telia Sweden AB", [400.0, 405.0, 398.0, 402.0], now - 3600)
    page = make_page()

    page._on_result_ready(SpeedTestResult(
        download_mbps=95.0, upload_mbps=40.0, ping_ms=12.0, server_name="Telenor AB",
        server_city="Stockholm", server_country="SE", backend="Ookla CLI"))

    assert not page._drop_banner.isVisible()
    assert "on Telenor AB" in page._comparison_lbl.text()
