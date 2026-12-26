"""Tests for ui/pages/trend_page.py"""
from __future__ import annotations

import time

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
    from ui.pages.trend_page import TrendPage
    store = _make_store(tmp_path)
    p = TrendPage(store=store)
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
    from ui.pages.trend_page import TrendPage  # noqa: F401


def test_instantiation(page):
    assert page is not None


def test_has_scan_requested_signal(page):
    assert hasattr(page, "scan_requested")


def test_rtt_headline_hidden_with_no_data(page):
    """Stability Sprint 2 (G11): _update_rtt_headline() now reads a single
    SQL aggregate (query_rtt_weekly_avg()) instead of scanning every host's
    raw RTT history on the main thread."""
    page._update_rtt_headline()
    assert page._headline_lbl.isHidden() is True


def test_rtt_headline_shows_this_week_average(tmp_path):
    from modules.metric_store import MetricStore
    from ui.pages.trend_page import TrendPage
    store = MetricStore(db_path=tmp_path / "trend2.db")
    now = int(time.time())
    store.record_rtt("8.8.8.8", 10.0, ts=now - 3600)
    store.record_rtt("8.8.8.8", 20.0, ts=now - 7200)
    p = TrendPage(store=store)
    p._update_rtt_headline()
    assert p._headline_lbl.isHidden() is False
    assert "15" in p._headline_lbl.text()
    p.deleteLater()
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()
    store.close()


def test_refresh_with_rtt_data(tmp_path):
    """Trend page should render without error when RTT data is available."""
    from modules.metric_store import MetricStore
    from ui.pages.trend_page import TrendPage
    store = MetricStore(db_path=tmp_path / "trend.db")
    ts = int(time.time())
    for i in range(5):
        store.record_rtt("8.8.8.8", ts + i * 60, 20.0 + i, 0.0)
    p = TrendPage(store=store)
    refresh = getattr(p, "refresh", None) or getattr(p, "_load_data", None)
    if refresh:
        refresh()
    assert p is not None
    try:
        p.deleteLater()
    except RuntimeError:
        pass  # already deleted
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()
    store.close()


# ── The page reaches its forecasts, and says how much it rests on (2.9.3) ─────

def _home(tmp_path, name, hours, step_s=600, rtt=lambda _hours_ago: 12.0):
    """A home that has been measured for so many hours."""
    from modules.metric_store import MetricStore
    store = MetricStore(db_path=tmp_path / f"{name}.db")
    now = int(time.time())
    for ts in range(now - int(hours * 3600), now, step_s):
        store.record_rtt("8.8.8.8", rtt((now - ts) / 3600), 0.0, 1.0, ts=ts)
    return store


def _opened(qt_app, store):
    from tests._wait import until
    from ui.pages.trend_page import TrendPage
    page = TrendPage(store=store)
    page.resize(1100, 700)
    page.show()
    until(lambda: page._last_report is not None)
    return page


def _close(qt_app, page, store):
    page.close()
    if page._worker is not None:
        page._worker.wait(5000)
    page.deleteLater()
    for _ in range(3):
        qt_app.processEvents()
    store.close()


def _said(page):
    from PyQt6.QtWidgets import QAbstractButton, QLabel
    return [w.text() for kind in (QLabel, QAbstractButton) for w in page.findChildren(kind)
            if w.isVisible() and w.text()]


def test_opening_the_page_shows_the_forecasts(qt_app, tmp_path):
    """The button "Run Analysis" was behind a start panel that only a finished analysis took away."""
    store = _home(tmp_path, "day", hours=30, rtt=lambda ago: 60 - ago)
    page = _opened(qt_app, store)
    try:
        assert page._table.isVisible() and page._table.rowCount() >= 2
        assert page._table.item(0, 0).text() == "8.8.8.8"
        assert not [t for t in _said(page) if "Start Logger" in t or "No trend data yet" in t]
    finally:
        _close(qt_app, page, store)


def test_it_says_how_many_days_are_still_missing(qt_app, tmp_path):
    """It asked for the Network Logger, which runs already and has nothing to do with the forecasts."""
    store = _home(tmp_path, "young", hours=12)
    page = _opened(qt_app, store)
    try:
        assert "12 hours of history so far" in page._status_lbl.text(), page._status_lbl.text()
        assert "2 days 12 hours" in page._status_lbl.text()
        assert not [t for t in _said(page) if "Network Logger" in t]
    finally:
        _close(qt_app, page, store)
    store = _home(tmp_path, "grown", hours=4 * 24)
    page = _opened(qt_app, store)
    try:
        assert "so far" not in page._status_lbl.text() and "Last run" in page._status_lbl.text()
    finally:
        _close(qt_app, page, store)


def test_a_fresh_start_needs_no_button(qt_app, tmp_path):
    store = _home(tmp_path, "empty", hours=0)
    page = _opened(qt_app, store)
    try:
        said = " ".join(_said(page))
        assert "No trend data yet" in said and "by itself" in said and "Start Logger" not in said
        assert page._headline_lbl.isHidden()
    finally:
        _close(qt_app, page, store)


def test_no_green_line_without_a_comparison(qt_app, tmp_path):
    """"RTT this week: 0ms avg (no prior week data)", in green, two minutes after the first start."""
    from ui import styles as _s
    store = _home(tmp_path, "first_week", hours=48, rtt=lambda _ago: 0.4)
    page = _opened(qt_app, store)
    try:
        line = page._headline_lbl
        assert line.text() == ("RTT this week: 0.4 ms on average. The comparison with the week before "
                               "starts in 5 days.")
        assert _s.GREEN not in line.styleSheet() and _s.TEXT_PRIMARY in line.styleSheet()
    finally:
        _close(qt_app, page, store)
    store = _home(tmp_path, "second_week", hours=10 * 24, step_s=3600, rtt=lambda ago: 40.0 if ago > 7 * 24 else 12.0)
    page = _opened(qt_app, store)
    try:
        assert page._headline_lbl.text() == "RTT this week: 12 ms on average, 28 ms less than the week before."
        assert _s.GREEN in page._headline_lbl.styleSheet()
    finally:
        _close(qt_app, page, store)
