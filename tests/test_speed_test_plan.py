"""
S3 / step 3c (product-surface audit 2026-12-08) — ask once for the plan speed, then show
every result against it.

After a successful test, with no plan set and the question not yet answered, the Speed Test
page shows "What download speed does your internet plan promise? [ ] Mbps [Save] [Not now]".
Save or Not now both close it for good (speed_test/plan_prompt_done). With a plan, the
Download tile reads "Mbps · 43 % of your 500 Mbps plan" (amber below 60 %) and the history
chart draws a dashed "Plan 500 Mbps" line. RULE-T7: driven through the real page.
"""
from __future__ import annotations

import time

import pytest

try:
    from PyQt6.QtCore import QSettings
    from PyQt6.QtWidgets import QApplication
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)

from modules.speed_tester_backends import SpeedTestResult
from ui import styles as _s
from ui.pages.speed_test_page import PLAN_PROMPT_DONE_KEY, SpeedTestPage

_PLAN_KEY = "traffic/plan_speed_mbps"


def _pump():
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()


def _qs():
    return QSettings("NetSentinel", "NetSentinel")


@pytest.fixture(autouse=True)
def clean_plan_settings():
    for key in (_PLAN_KEY, PLAN_PROMPT_DONE_KEY):
        _qs().remove(key)
    yield
    for key in (_PLAN_KEY, PLAN_PROMPT_DONE_KEY):
        _qs().remove(key)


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


def _result(mbps=214.6, ping=14.0) -> SpeedTestResult:
    return SpeedTestResult(download_mbps=mbps, upload_mbps=38.2, ping_ms=ping,
                           server_name="SUNET", server_city="Stockholm",
                           server_country="SE", backend="Ookla CLI")


def _is_amber(label) -> bool:
    return f"color:{_s.AMBER}" in label.styleSheet()


def test_a_successful_test_with_no_plan_asks_for_it(page):
    assert not page._plan_prompt.isVisible()
    page._on_result_ready(_result())
    assert page._plan_prompt.isVisible()
    assert not page._plan_save_btn.isEnabled(), "Save stays disabled at 0 Mbps"
    assert page._unit_down.text() == "Mbps"


def test_save_stores_the_plan_closes_the_question_and_shows_the_share(page):
    page._on_result_ready(_result(214.6))
    assert page._plan_prompt.isVisible()
    page._plan_spin.setValue(500)
    assert page._plan_save_btn.isEnabled()
    page._plan_save_btn.click()

    assert _qs().value(_PLAN_KEY, 0.0, type=float) == 500.0
    assert _qs().value(PLAN_PROMPT_DONE_KEY, False, type=bool) is True
    assert not page._plan_prompt.isVisible()
    assert page._unit_down.text() == "Mbps · 43 % of your 500 Mbps plan"
    assert _is_amber(page._unit_down), "43 % is below 60 % of the plan"

    page._on_result_ready(_result(214.6))
    assert not page._plan_prompt.isVisible(), "asked once"


def test_not_now_closes_the_question_for_good_without_a_plan(page):
    page._on_result_ready(_result())
    assert page._plan_prompt.isVisible()
    page._plan_later_btn.click()
    assert not page._plan_prompt.isVisible()
    assert _qs().value(PLAN_PROMPT_DONE_KEY, False, type=bool) is True
    assert _qs().value(_PLAN_KEY, 0.0, type=float) == 0.0

    page._on_result_ready(_result())
    assert not page._plan_prompt.isVisible()
    assert page._unit_down.text() == "Mbps"


def test_with_a_plan_set_there_is_no_question_and_the_tile_shows_the_share(page):
    _qs().setValue(_PLAN_KEY, 500.0)
    page._on_result_ready(_result(490.0))
    assert not page._plan_prompt.isVisible()
    assert page._unit_down.text() == "Mbps · 98 % of your 500 Mbps plan"
    assert not _is_amber(page._unit_down)


def test_a_failed_test_does_not_ask(page):
    page._on_result_ready(_result(mbps=0.0, ping=1_800_000.0))
    assert not page._plan_prompt.isVisible()


def _chart_labels(page):
    return [line.get_label() for ax in page._hist_chart_fig.axes for line in ax.get_lines()]


def test_history_chart_draws_the_plan_line_only_with_a_plan(page, store):
    now = int(time.time())
    for i, mbps in enumerate((480.0, 210.0, 230.0)):
        store.record_speed_test(download_mbps=mbps, upload_mbps=40.0, ping_ms=12.0,
                                server_name="Telenor AB", server_city="Stockholm",
                                server_country="SE", ts=now - (3 - i) * 3600)
    page._refresh_history_chart()
    assert not any(lbl.startswith("Plan ") for lbl in _chart_labels(page))

    _qs().setValue(_PLAN_KEY, 500.0)
    page._refresh_history_chart()
    assert "Plan 500 Mbps" in _chart_labels(page)


def test_settings_card_is_named_for_speed_and_data_cap_and_stays_under_monitoring():
    from ui.pages.settings_page import SettingsPage
    p = SettingsPage()
    try:
        cards = {title: cat for _card, title, _kw, cat in p._all_cards}
        assert cards.get("Internet plan: speed and data cap") == "Monitoring"
        assert "Internet Plan" not in cards
    finally:
        p.deleteLater()
        _pump()

