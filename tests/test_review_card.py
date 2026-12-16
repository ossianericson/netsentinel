"""ui/widgets/review_card.py and its places in the app (RULE-T7)."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest

pytest.importorskip("PyQt6", reason="PyQt6 not installed")

from modules.review_prompt import MIN_DAYS_USED, ReviewState  # noqa: E402


@pytest.fixture
def opened(monkeypatch):
    """Captures opened links — a test must never launch the Store or a browser."""
    urls: list[str] = []
    ok = SimpleNamespace(value=True)

    def _open(url):
        urls.append(url.toString())
        return ok.value

    monkeypatch.setattr("ui.widgets.review_card.QDesktopServices.openUrl", _open)
    return SimpleNamespace(urls=urls, ok=ok)


@pytest.fixture
def ready():
    """A user who has used the app long enough to be asked."""
    from PyQt6.QtCore import QSettings
    from ui.widgets import review_card as rc
    rc.save_state(ReviewState(days_used=MIN_DAYS_USED))
    yield rc
    QSettings("NetSentinel", "NetSentinel").remove(rc.STATE_KEY)


@pytest.fixture
def page(qt_app, ready):
    from PyQt6.QtCore import QSettings
    from ui.pages.diagnosis_page import DiagnosisPage
    qs = QSettings("NetSentinel", "NetSentinel")
    saved = qs.value("diagnosis/history")
    p = DiagnosisPage()
    yield p
    if saved is None:
        qs.remove("diagnosis/history")
    else:
        qs.setValue("diagnosis/history", saved)
    p.deleteLater()
    for _ in range(3):
        qt_app.processEvents()


def _result(*categories):
    return SimpleNamespace(
        global_severity="MEDIUM" if categories else "INFO", plain_summary="Summary",
        findings=[SimpleNamespace(severity="MEDIUM", headline=c, remediation="", category=c,
                                  detail="", verify_step="") for c in categories])


def test_card_appears_under_a_finished_diagnosis(page):
    assert page._review_card.isHidden()
    page._show_result(_result("High Jitter — Unstable Latency"))
    assert not page._review_card.isHidden()


def test_card_stays_hidden_when_the_diagnosis_found_the_network_down(page):
    page._show_result(_result("External ISP Issue"))
    assert page._review_card.isHidden()


def test_card_stays_hidden_for_a_new_user(page, ready):
    ready.save_state(ReviewState(days_used=1))
    page._show_result(_result())
    assert page._review_card.isHidden()


def test_run_again_hides_the_card(page):
    page._show_result(_result())
    page._reset()
    assert page._review_card.isHidden()


def test_an_offer_nobody_saw_is_not_counted(page, ready):
    """The run can finish while the user is on another page."""
    page._show_result(_result())
    assert ready.load_state().times_shown == 0


def test_a_seen_offer_is_counted_once(qt_app, ready):
    card = ready.ReviewCard()
    try:
        card.offer("slow", [])
        assert card.isVisible()
        card.hide()
        card.show()
        assert ready.load_state().times_shown == 1
    finally:
        card.deleteLater()
        qt_app.processEvents()


def test_not_now_hides_the_card_and_opens_nothing(page, opened):
    page._show_result(_result())
    page._review_card._later_btn.click()
    assert page._review_card.isHidden()
    assert opened.urls == []


@pytest.mark.parametrize("store_build", [True, False])
def test_review_button_opens_the_right_page_and_never_asks_again(
        qt_app, ready, opened, monkeypatch, store_build):
    monkeypatch.setattr("modules.utils.is_store_app", lambda: store_build)
    card = ready.ReviewCard()
    try:
        card.offer("slow", [])
        card._review_btn.click()
        url = urlparse(opened.urls[0])
        if store_build:
            assert (url.scheme, url.hostname) == ("ms-windows-store", "review")
            assert parse_qs(url.query)["ProductId"] == ["9NZ124C7HJWS"]
        else:
            assert (url.scheme, url.hostname) == ("https", "github.com")
        assert card.isHidden()
        assert ready.load_state().done
    finally:
        card.deleteLater()
        qt_app.processEvents()


def test_a_link_that_does_not_open_is_reported(ready, opened, monkeypatch):
    shown = []
    monkeypatch.setattr("ui.widgets.review_card.ToastManager.show",
                        lambda msg, *a, **k: shown.append(msg))
    opened.ok.value = False
    assert ready.open_review_page() is False
    assert shown
    assert not ready.load_state().done


def test_note_app_used_counts_today_once(ready):
    ready.save_state(ReviewState())
    ready.note_app_used()
    ready.note_app_used()
    state = ready.load_state()
    assert state.days_used == 1
    assert state.last_day == dt.date.today().isoformat()


def test_startup_visit_check_counts_the_day(ready):
    from ui.tabs_logger import _LoggerTabMixin
    ready.save_state(ReviewState())
    stub = SimpleNamespace(_home_page=SimpleNamespace(), _store=None)
    _LoggerTabMixin._compute_last_visit_summary(stub)
    assert ready.load_state().days_used == 1


def test_rate_action_in_command_palette(opened, ready):
    from pathlib import Path
    from ui.nav.builder import _NavBuilderMixin
    src = Path("ui/nav/builder.py").read_text(encoding="utf-8")
    assert '"label": "Rate NetSentinel"' in src
    _NavBuilderMixin._on_palette_action(SimpleNamespace(), "Rate NetSentinel")
    assert len(opened.urls) == 1


def test_help_page_has_a_rate_button(qt_app, opened, ready):
    from PyQt6.QtWidgets import QPushButton
    from ui.help_tab import build_help_tab
    page = build_help_tab(SimpleNamespace(
        _open_settings_dialog=lambda: None, _check_for_updates=lambda: None))
    try:
        btn = next(b for b in page.findChildren(QPushButton) if b.text() == "Rate NetSentinel")
        btn.click()
        assert len(opened.urls) == 1
    finally:
        page.deleteLater()
        qt_app.processEvents()
