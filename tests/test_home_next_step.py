"""Home shows what the user can do now: only the scan card before the first scan, then one
next step directly under it (first-run plan 2026-12-17, C1)."""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

try:
    from PyQt6.QtWidgets import QLabel, QPushButton
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)

from PyQt6.QtCore import QSettings

from modules.traffic_insights import UsageInsight
from tests.test_home_page import _cleanup_home_pages, _make_page  # noqa: F401 — autouse fixture


@pytest.fixture(autouse=True)
def _clean_settings():
    qs = QSettings("NetSentinel", "NetSentinel")
    qs.clear()
    yield
    qs.clear()


def _empty_store():
    store = MagicMock()
    store.get_known_devices.return_value = {}
    store.query_speed_test_history.return_value = []
    store.query_app_traffic_category_totals_range.return_value = {}
    return store


def _sections(page) -> list:
    """The scroll area's visible sections, top to bottom."""
    lay = page._health_card.parentWidget().layout()
    widgets = [lay.itemAt(i).widget() for i in range(lay.count())]
    return [w for w in widgets if w is not None and not w.isHidden()]


def _sug(key: str, text: str = "", **extra) -> dict:
    return {"action_key": key, "text": text or key, "action_label": "Go →",
            "target": "Devices", "priority": "high", **extra}


def _shown_steps(page) -> list[str]:
    if page._suggestions_card.isHidden():
        return []
    texts = []
    for i in range(page._suggestions_inner.count()):
        row = page._suggestions_inner.itemAt(i).widget()
        if not row.isHidden():
            texts.append(row.findChildren(QLabel)[1].text())
    return texts


class TestBeforeTheFirstScan:
    def test_home_shows_only_the_scan_card(self):
        page = _make_page(store=_empty_store())
        assert _sections(page) == [page._hero_card]
        assert page._hero_sub.text() == (
            "See every device on your network. Your devices appear first; "
            "the full scan takes about a minute.")

    def test_nothing_else_appears_while_the_app_keeps_updating(self):
        page = _make_page(store=_empty_store())
        page.set_monitor_pills(False, False, False, False)
        page.set_suggestions([_sug("a")])
        page._refresh_alert_scope_card()
        page.refresh_checklist()
        assert _sections(page) == [page._hero_card]
        assert page._monitoring_nudge.isHidden() and page._btn_start_logger.isHidden()

    def test_during_the_scan_the_text_says_what_comes(self):
        page = _make_page(store=_empty_store())
        page.set_scanning(True)
        assert page._hero_sub.text() == (
            "Your devices appear first. The full scan takes about a minute.")


class TestAfterTheFirstScan:
    def _scanned(self):
        page = _make_page(store=_empty_store())
        page.set_monitor_pills(False, False, False, True)
        page.set_suggestions([_sug("a", "first"), _sug("b", "second")])
        page.set_scanning(True)
        page.set_device_count(5)
        page.set_scanning(False)
        return page

    def test_the_next_step_is_directly_under_the_scan_card(self):
        page = self._scanned()
        assert _sections(page)[:4] == [
            page._health_card, page._hero_card, page._suggestions_sec, page._suggestions_card]
        assert _shown_steps(page) == ["first"]
        assert page._hero_sub.isHidden()

    def test_the_checklist_starts_collapsed_and_opens(self):
        page = self._scanned()
        card = page._setup_card_top
        assert not card.isHidden() and card._setup_body.isHidden()
        assert card._setup_collapse_btn.text() == "▶"
        card._setup_collapse_btn.click()
        assert not card._setup_body.isHidden()

    def test_a_finished_checklist_does_not_come_back(self):
        QSettings("NetSentinel", "NetSentinel").setValue("setup/all_done", True)
        assert self._scanned()._setup_card_top.isHidden()

    def test_the_next_one_appears_when_one_is_snoozed_or_done(self):
        page = self._scanned()
        page.set_suggestions([_sug("a"), _sug("b"), _sug("c")])
        page._snooze_suggestion("a")
        assert _shown_steps(page) == ["b"]
        row = page._suggestions_inner.itemAt(0).widget()
        row.findChildren(QPushButton)[0].click()
        assert _shown_steps(page) == ["c"]

    def test_monitoring_is_off_only_when_it_is(self):
        page = self._scanned()
        assert page._monitoring_nudge.isHidden()
        page.set_monitor_pills(False, False, False, False)
        assert not page._monitoring_nudge.isHidden()

    def test_no_advertising(self):
        page = self._scanned()
        shown = " ".join(lbl.text() for w in _sections(page) for lbl in w.findChildren(QLabel))
        assert "Did you know" not in shown and "animated" not in shown


class TestTrafficCards:
    """They answer a question with data, so without data they are not there."""

    def test_hidden_until_there_is_data(self):
        page = _make_page(store=_empty_store())
        page.set_device_count(5)
        assert page._bandwidth_card.isHidden() and page._usage_card.isHidden()
        page.on_bandwidth_update({"label": "TV", "share_pct": 80, "bytes_total": 10})
        assert not page._bandwidth_card.isHidden()

    def test_usage_appears_with_a_week_of_data(self):
        page = _make_page(store=_empty_store())
        page._usage_card._apply_insight(UsageInsight(
            has_data=True, household_total_bytes=10**9, dominant_category="Streaming"))
        assert not page._usage_card.isHidden()
