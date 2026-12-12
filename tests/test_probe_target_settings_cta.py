"""B2 (RULE-T7): the probes:target_unreachable condition's "Open Settings" button opens
App Settings on the Probe Targets card.

"Settings" is a SPECIAL label with no nav page: ``_nav_rail_go_to("Settings")`` did
nothing, so the button (and Home's "Advanced" shortcut) silently went nowhere. No test
constructs a Dashboard (RULE-TP4-DASH): the nav slots run on a stub.
"""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

QtWidgets = pytest.importorskip("PyQt6.QtWidgets")

from modules.app_health import AppHealth  # noqa: E402
from modules.app_health_catalogue import (  # noqa: E402
    PROBE_TARGET_UNREACHABLE,
    SCHEDULED_SPEED_TEST,
)
from ui.nav.builder import _NavBuilderMixin  # noqa: E402

_made: list = []


@pytest.fixture(autouse=True)
def _release(qt_app):
    yield
    for obj in _made:
        try:
            obj.deleteLater()
        except RuntimeError:
            pass  # already destroyed with its parent
    _made.clear()
    for _ in range(3):
        qt_app.processEvents()


def _keep(obj):
    _made.append(obj)
    return obj


def _probe_condition():
    health = AppHealth()
    health.report_failure(PROBE_TARGET_UNREACHABLE)
    return health.active()


def test_the_strip_button_asks_for_the_probe_targets_card(qt_app):
    from ui.widgets.app_health_strip import AppHealthStrip

    strip = _keep(AppHealthStrip())
    cards, pages = [], []
    strip.open_settings_card.connect(cards.append)
    strip.navigate_to.connect(pages.append)
    strip.set_conditions(_probe_condition())

    (row,) = strip.rows()
    assert row.cta_button.text() == "Open Settings"
    row.cta_button.click()
    assert cards == ["Probe Targets"]
    assert pages == []


def test_a_page_cta_still_navigates(qt_app):
    from ui.widgets.app_health_strip import AppHealthStrip

    health = AppHealth()
    health.report_failure(SCHEDULED_SPEED_TEST)
    strip = _keep(AppHealthStrip())
    cards, pages = [], []
    strip.open_settings_card.connect(cards.append)
    strip.navigate_to.connect(pages.append)
    strip.set_conditions(health.active())
    strip.rows()[0].cta_button.click()
    assert pages == ["Speed Test"] and cards == []


def test_home_relays_the_settings_card_request(qt_app):
    from ui.pages.home_page import HomePage

    page = _keep(HomePage(store=None))
    cards: list = []
    page.open_settings_card.connect(cards.append)
    page.set_app_health(_probe_condition())
    page._app_health_strip.rows()[0].cta_button.click()
    assert cards == ["Probe Targets"]


def test_show_card_selects_its_category_and_clears_the_search(qt_app):
    from ui.pages.settings_page import SettingsPage

    page = _keep(SettingsPage())
    page._on_category_changed("Alerts")
    page._settings_search.setText("theme")
    probe_card = next(c for c, title, _, _ in page._all_cards if title == "Probe Targets")
    assert probe_card.isHidden()

    assert page.show_card("Probe Targets") is True

    assert page._active_category == "Monitoring"
    assert page._settings_search.text() == ""
    assert not probe_card.isHidden()


def test_show_card_with_an_unknown_title_changes_nothing(qt_app):
    from ui.pages.settings_page import SettingsPage

    page = _keep(SettingsPage())
    page._on_category_changed("Alerts")
    assert page.show_card("No Such Card") is False
    assert page._active_category == "Alerts"


class _Stub(_NavBuilderMixin):
    def __init__(self):
        self.nav_calls: list = []
        self.opened = 0
        self._settings_page = MagicMock()

    def _nav_rail_go_to(self, label, _push_history=False):
        self.nav_calls.append(label)

    def _open_settings_dialog(self):
        self.opened += 1


def test_settings_label_opens_the_settings_dialog():
    stub = _Stub()
    stub._on_overview_navigate("Settings")
    assert stub.opened == 1
    assert stub.nav_calls == []


def test_open_settings_card_opens_the_dialog_on_that_card():
    stub = _Stub()
    stub._open_settings_card("Probe Targets")
    assert stub.opened == 1
    stub._settings_page.show_card.assert_called_once_with("Probe Targets")
