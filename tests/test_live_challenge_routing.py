"""Home's Network Logger banner routes a connectivity failure to What's Wrong?.

The banner has three triggers (ui/pages/log_source_panel.py::_build_live_scenario):
a new device, a slow DNS answer, and 3+ failed checks in a row. All three opened
Lab Mode. For the connectivity failure the useful next step is the connection
watch (What's Wrong? → "My connection keeps dropping"); the other two keep their
Lab Mode challenge.
"""
from __future__ import annotations

import pytest

try:
    from PyQt6.QtWidgets import QApplication
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)


class _Entry:
    def __init__(self, arp_event=""):
        self.arp_event = arp_event
        self.dns_ms = -1
        self.host = "1.1.1.1"
        self.status = "FAIL"


def _scenario(kind):
    from ui.pages.log_source_panel import _build_live_scenario
    if kind == "connectivity":
        return _build_live_scenario(_Entry(), consecutive_fails=3)
    return _build_live_scenario(_Entry(arp_event="NEW 192.168.1.77"))


def _stub(scenario):
    from ui.tabs_logger import _LoggerTabMixin

    class _Lab:
        def __init__(self):
            self.injected = []

        def inject_live_challenge(self, sc):
            self.injected.append(sc)

    class _Dash(_LoggerTabMixin):
        def __init__(self):
            self._pending_live_scenario = scenario
            self._lab_mode_page = _Lab()
            self.calls = []

        def _on_diagnose_symptom(self, key):
            self.calls.append(("diagnose", key))

        def _nav_rail_go_to(self, label, _push_history=False):
            self.calls.append(("nav", label))

    return _Dash()


def test_connectivity_failure_opens_the_connection_watch():
    dash = _stub(_scenario("connectivity"))
    dash._on_investigate_live()
    assert dash.calls == [("diagnose", "dropping")]
    assert dash._lab_mode_page.injected == []
    assert dash._pending_live_scenario is None


def test_one_lost_round_of_pings_puts_no_warning_on_home():
    """Three failed pings are the three test addresses, once: a second without Wi-Fi."""
    dash = _stub(None)
    dash._home_page = None            # on_live_challenge() on it would raise
    dash._on_live_challenge(_scenario("connectivity"))
    assert dash._pending_live_scenario is None


def test_other_events_still_open_lab_mode():
    from ui.nav.labels import NavLabel as L
    sc = _scenario("new_device")
    dash = _stub(sc)
    dash._on_investigate_live()
    assert dash.calls == [("nav", L.LAB_MODE)]
    assert dash._lab_mode_page.injected == [sc]


def test_home_banner_button_names_the_next_step(qt_app):
    from ui.pages.home_page import HomePage
    page = HomePage()
    try:
        page.show_past_outage("05:25", "05:31")
        assert page._lc_text.text() == "Your internet connection was down from 05:25 to 05:31."
        assert page._lc_diagnose.text() == "Diagnose →"
        page.on_live_challenge(_scenario("new_device"))
        assert page._lc_diagnose.text() == "Investigate →"
    finally:
        page.deleteLater()
        app = QApplication.instance()
        if app:
            for _ in range(3):
                app.processEvents()
