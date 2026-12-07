"""
Tests for ui/pages/home_page.py

Covers:
  • HomePage and StandardWelcomePage import cleanly
  • HomePage(store=None) constructs without error
  • on_grade() updates the grade circle text
  • on_speed_result() updates the speed card
  • on_cycle_done() updates devices and stability cards
  • on_alert() adds rows to the alert strip and caps at 3
  • _preload_from_store() populates cards when store has data
  • _preload_from_store() is a no-op when store is None
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

try:
    from PyQt6.QtWidgets import QApplication
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)


# ---------------------------------------------------------------------------
# RULE-WIN4 compliance: keep created pages alive until deleteLater() runs.
# Python GC destroys C++ objects immediately on scope-exit, but HomePage
# starts a 0ms QTimer in __init__.  Storing every page here prevents
# premature destruction; the autouse fixture below drains the list via
# deleteLater() + 3× processEvents() after every test.
# ---------------------------------------------------------------------------
_created_pages: list = []


@pytest.fixture(autouse=True)
def _cleanup_home_pages():
    yield
    app = QApplication.instance()
    # Schedule Qt-side deletion while we still hold Python references
    for page in _created_pages:
        try:
            page.deleteLater()
        except RuntimeError:
            pass  # already destroyed — safe to skip
    # processEvents() alone does NOT process DeferredDelete in Qt6; call
    # sendPostedEvents(DeferredDelete) explicitly so pages are actually freed.
    if app:
        try:
            from PyQt6.QtCore import QCoreApplication, QEvent
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        except Exception:
            pass  # non-fatal
        for _ in range(3):
            app.processEvents()
    # Now release Python references — C++ objects already deleted by Qt above
    _created_pages.clear()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_page(store=None):
    from ui.pages.home_page import HomePage
    page = HomePage(store=store)
    _created_pages.append(page)
    return page


class TestLiveChallengeBanner:
    """F-22: the live-event banner's button must open Lab Mode (via
    investigate_live_requested), not silently go to What's Wrong? instead."""

    def test_button_label_matches_help_text(self):
        page = _make_page()
        assert page._lc_diagnose.text() == "Investigate →"

    def test_click_emits_investigate_live_requested_not_navigate_to(self):
        page = _make_page()
        page.on_live_challenge(SimpleNamespace(title="New device detected"))

        investigate_calls = []
        navigate_calls = []
        page.investigate_live_requested.connect(lambda: investigate_calls.append(1))
        page.navigate_to.connect(navigate_calls.append)

        page._lc_diagnose.click()

        assert investigate_calls == [1]
        assert navigate_calls == []


def _make_alert(severity: str = "WARNING", message: str = "Test alert"):
    return SimpleNamespace(severity=severity, message=message)


def _make_speed_result(dl: float = 100.0, ul: float = 50.0, ping: float = 10.0):
    return SimpleNamespace(
        download_mbps=dl,
        upload_mbps=ul,
        ping_ms=ping,
        server_name="Test",
        server_city="City",
        server_country="XX",
        backend="test",
    )


# ---------------------------------------------------------------------------
# Import / instantiation
# ---------------------------------------------------------------------------

class TestImport:
    def test_home_page_imports(self):
        from ui.pages.home_page import HomePage  # noqa: F401
        assert HomePage is not None

    def test_standard_welcome_page_imports(self):
        from ui.pages.home_page import StandardWelcomePage  # noqa: F401
        assert StandardWelcomePage is not None


class TestConstruction:
    def test_constructs_with_no_store(self):
        page = _make_page()
        assert page is not None

    def test_constructs_with_mock_store(self):
        store = MagicMock()
        store.query_speed_test_history.return_value = []
        store.get_known_devices.return_value = {}
        page = _make_page(store=store)
        assert page is not None

    def test_alert_count_zero_on_init(self):
        page = _make_page()
        assert page._alert_count == 0


# ---------------------------------------------------------------------------
# on_grade()
# ---------------------------------------------------------------------------

class TestOnGrade:
    def test_grade_a_sets_text(self):
        page = _make_page()
        page.on_grade("A", 95.0)
        assert page._grade_circle.text() == "A"

    def test_grade_b_sets_text(self):
        page = _make_page()
        page.on_grade("B", 82.0)
        assert page._grade_circle.text() == "B"

    def test_grade_f_sets_text(self):
        page = _make_page()
        page.on_grade("F", 30.0)
        assert page._grade_circle.text() == "F"


# ---------------------------------------------------------------------------
# on_speed_result()
# ---------------------------------------------------------------------------

class TestOnSpeedResult:
    def test_speed_card_updated(self):
        page = _make_page()
        result = _make_speed_result(dl=200.0, ul=80.0)
        page.on_speed_result(result)
        assert "200" in page._speed_card._val_lbl.text()

    def test_upload_shown_in_sub(self):
        page = _make_page()
        result = _make_speed_result(dl=100.0, ul=45.0)
        page.on_speed_result(result)
        assert "45" in page._speed_card._sub_lbl.text()


# ---------------------------------------------------------------------------
# on_cycle_done()
# ---------------------------------------------------------------------------

class TestOnCycleDone:
    def test_devices_card_shows_count(self):
        page = _make_page()
        devices = [{"ip": "192.168.1.1", "risk_level": "LOW"}] * 5
        page.on_cycle_done({"devices": devices, "rtts": {}})
        assert page._devices_card._val_lbl.text() == "5"

    def test_stability_card_set_when_rtts_present(self):
        page = _make_page()
        page.on_cycle_done({"devices": [], "rtts": {"1.1.1.1": 20.0}})
        # Value should contain "ms"
        assert "ms" in page._stability_card._val_lbl.text()

    def test_zero_devices_shows_zero_state(self):
        page = _make_page()
        page.on_cycle_done({"devices": [], "rtts": {}})
        assert page._devices_card._val_lbl.text() == "0"

    def test_results_strip_hidden_before_first_scan(self):
        page = _make_page()
        assert page._results_strip.isHidden()

    def test_results_strip_shown_after_first_scan(self):
        page = _make_page()
        devices = [{"ip": "192.168.1.1", "risk_level": "LOW"}]
        page.on_cycle_done({"devices": devices, "rtts": {}})
        assert not page._results_strip.isHidden()

    def test_results_strip_device_count_text(self):
        page = _make_page()
        devices = [{"ip": f"192.168.1.{i}", "risk_level": "LOW"} for i in range(7)]
        page.on_cycle_done({"devices": devices, "rtts": {}})
        assert "7" in page._res_devices_lbl.text()

    def test_results_strip_security_green_when_no_at_risk(self):
        from ui.styles import GREEN
        page = _make_page()
        devices = [{"ip": "192.168.1.1", "risk_level": "LOW"}]
        page.on_cycle_done({"devices": devices, "rtts": {}})
        assert GREEN in page._res_security_dot.styleSheet()

    def test_results_strip_security_red_when_at_risk(self):
        from ui.styles import RED
        page = _make_page()
        devices = [{"ip": "192.168.1.1", "risk_level": "HIGH"}]
        page.on_cycle_done({"devices": devices, "rtts": {}})
        assert RED in page._res_security_dot.styleSheet()

    def test_results_strip_connection_rtt_shown(self):
        page = _make_page()
        devices = [{"ip": "192.168.1.1", "risk_level": "LOW"}]
        page.on_cycle_done({"devices": devices, "rtts": {"8.8.8.8": 35.0}})
        assert "ms" in page._res_conn_lbl.text()


# ---------------------------------------------------------------------------
# on_alert()
# ---------------------------------------------------------------------------

class TestOnAlert:
    def test_first_alert_hides_no_alerts_label(self):
        page = _make_page()
        assert not page._no_alerts_lbl.isHidden()
        page.on_alert(_make_alert())
        assert page._no_alerts_lbl.isHidden()

    def test_alert_count_increments(self):
        page = _make_page()
        page.on_alert(_make_alert())
        assert page._alert_count == 1

    def test_alert_capped_at_three(self):
        page = _make_page()
        for i in range(5):
            page.on_alert(_make_alert(message=f"Alert {i}"))
        assert page._alert_count == 3


# ---------------------------------------------------------------------------
# _preload_from_store()
# ---------------------------------------------------------------------------

class TestPreloadFromStore:
    def test_no_op_when_store_is_none(self):
        """Must not raise when store is None."""
        page = _make_page(store=None)
        page._preload_from_store()  # explicit call — no error expected

    def test_speed_card_populated_from_store(self):
        from modules.metric_store import SpeedTestPoint
        row = SpeedTestPoint(
            ts=1_700_000_000, download_mbps=300.0, upload_mbps=120.0,
            ping_ms=5.0, server_name="Test", server_city="City", server_country="XX",
        )
        store = MagicMock()
        store.query_speed_test_history.return_value = [row]
        store.get_known_devices.return_value = {}
        page = _make_page(store=store)
        page._preload_from_store()
        assert "300" in page._speed_card._val_lbl.text()

    def test_devices_card_populated_from_store(self):
        store = MagicMock()
        store.query_speed_test_history.return_value = []
        # Return 7 mock devices
        store.get_known_devices.return_value = {
            f"aa:bb:cc:dd:ee:{i:02x}": MagicMock() for i in range(7)
        }
        page = _make_page(store=store)
        page._preload_from_store()
        assert page._devices_card._val_lbl.text() == "7"

    def test_store_exception_does_not_propagate(self):
        store = MagicMock()
        store.query_speed_test_history.side_effect = RuntimeError("DB gone")
        store.get_known_devices.side_effect = RuntimeError("DB gone")
        page = _make_page(store=store)
        page._preload_from_store()  # must not raise


# ---------------------------------------------------------------------------
# MiniCard layout — RULE UX5 regression
# ---------------------------------------------------------------------------

class TestMiniCardLayout:
    """Regression: cards must not use setFixedHeight (clips text)."""

    def test_speed_card_has_no_fixed_height(self):
        """setFixedHeight clamps both min and max — causes text overflow."""
        page = _make_page()
        card = page._speed_card
        # A fixed height sets minimumHeight == maximumHeight == that value.
        # After the UX5 fix we use setMinimumHeight, so maximumHeight stays
        # at QWIDGETSIZE_MAX (16777215).
        assert card.maximumHeight() > 500, (
            "_MiniCard must not use setFixedHeight — use setMinimumHeight instead"
        )

    def test_stability_card_has_no_fixed_height(self):
        page = _make_page()
        card = page._stability_card
        assert card.maximumHeight() > 500, (
            "_MiniCard must not use setFixedHeight — use setMinimumHeight instead"
        )

    def test_devices_card_has_no_fixed_height(self):
        page = _make_page()
        card = page._devices_card
        assert card.maximumHeight() > 500, (
            "_MiniCard must not use setFixedHeight — use setMinimumHeight instead"
        )

    def test_speed_card_grows_with_long_value(self):
        """Card minimum height must accommodate a long value label."""
        page = _make_page()
        page.on_speed_result(_make_speed_result(dl=9999.9, ul=9999.9))
        assert page._speed_card.minimumHeight() >= 100


# ---------------------------------------------------------------------------
# Instant theme switching (Phase 4a) — live restyle, both directions
# ---------------------------------------------------------------------------

class TestLiveThemeSwitch:
    def test_card_frame_restyles_live_both_directions(self):
        """themed_ss-registered card frame flips BG_CARD on apply_theme."""
        from ui import styles as _s
        arctic = _s.THEMES["Arctic Clean"]["BG_CARD"]
        midnight = _s.THEMES["Midnight Pro"]["BG_CARD"]
        assert arctic != midnight

        original = _s.get_active_theme_name()
        try:
            _s.apply_theme("Arctic Clean")
            page = _make_page(store=None)
            app = QApplication.instance()
            if app:
                app.processEvents()

            ss_arctic = page._speed_card.styleSheet()
            assert arctic in ss_arctic and midnight not in ss_arctic

            _s.apply_theme("Midnight Pro")
            page.refresh_theme()   # dashboard fans this out on theme_changed
            ss_mid = page._speed_card.styleSheet()
            assert midnight in ss_mid and arctic not in ss_mid

            _s.apply_theme("Arctic Clean")
            page.refresh_theme()
            ss_back = page._speed_card.styleSheet()
            assert arctic in ss_back and midnight not in ss_back
        finally:
            _s.apply_theme(original)

    def test_refresh_theme_reapplies_cached_dynamic_state(self):
        """refresh_theme() re-invokes cached pill/monitor state after a switch."""
        from ui import styles as _s
        original = _s.get_active_theme_name()
        try:
            _s.apply_theme("Arctic Clean")
            page = _make_page(store=None)
            page.set_monitor_pills(True, False, True, False)
            page.set_monitoring_status(True, "1h", 0)
            page.on_cycle_done({
                "devices": [
                    {"mac": "aa:bb:cc:dd:ee:ff", "risk_level": "LOW", "is_new": False}
                ],
                "rtts": {"192.168.1.1": 20.0},
            })

            _s.apply_theme("Midnight Pro")
            page.refresh_theme()   # must not raise; re-applies cached state

            mid_card = _s.THEMES["Midnight Pro"]["BG_CARD"]
            # Inactive DHCP pill background uses the (now Midnight) card colour.
            assert mid_card in page._pill_dhcp.styleSheet()
        finally:
            _s.apply_theme(original)

    def test_scan_center_card_restyles_both_directions(self):
        """RULE-T3 regression: the Scan Center card must flip on a live switch.

        Phase 4a left it as a build-once ``setStyleSheet(f"...{_s.BG_CARD}...")``
        that never re-applied, so the card stayed dark after Midnight -> Arctic.
        It is now themed_ss-registered → apply_theme() re-renders it both ways.
        """
        from ui import styles as _s
        arctic = _s.THEMES["Arctic Clean"]["BG_CARD"]
        midnight = _s.THEMES["Midnight Pro"]["BG_CARD"]
        original = _s.get_active_theme_name()
        card = None
        try:
            _s.apply_theme("Midnight Pro")
            page = _make_page(store=None)
            card = page._build_scan_center_card()
            assert midnight in card.styleSheet()

            _s.apply_theme("Arctic Clean")   # _reapply_themed runs inside apply_theme
            assert arctic in card.styleSheet() and midnight not in card.styleSheet()

            _s.apply_theme("Midnight Pro")
            assert midnight in card.styleSheet()
        finally:
            _s.apply_theme(original)
            if card is not None:
                try:
                    card.deleteLater()
                except RuntimeError:
                    pass  # non-fatal — already gone
                app = QApplication.instance()
                if app:
                    for _ in range(3):
                        app.processEvents()


def _fresh_protoviz_nudge_key():
    from PyQt6.QtCore import QSettings
    QSettings("NetSentinel", "NetSentinel").remove("banner/protoviz_home_nudge_seen")


class TestProtovizNudgeCard:
    """Lab Mode Upgrade Phase L3 — dismissible Home nudge pointing to the
    Protocol Visualizer, reusing context_banners.py's banner/*_seen scheme.

    context_banners.py always targets QSettings("NetSentinel", "NetSentinel")
    explicitly, so it is NOT covered by conftest's isolated_settings fixture
    (which isolates only the org/app-name-derived QSettings() default
    constructor) — mirrors tests/test_context_banners.py's own pattern of an
    explicit setup/teardown fixture around the real key.
    """

    def setup_method(self):    _fresh_protoviz_nudge_key()
    def teardown_method(self): _fresh_protoviz_nudge_key()

    def test_visible_by_default(self):
        page = _make_page()
        assert page._protoviz_nudge_card.isVisibleTo(page)

    def test_open_button_emits_navigate_to_protocol_visualizer(self):
        page = _make_page()
        received = []
        page.navigate_to.connect(received.append)
        from PyQt6.QtWidgets import QPushButton
        buttons = page._protoviz_nudge_card.findChildren(QPushButton)
        go_btn = next(b for b in buttons if b.text() == "Open →")
        go_btn.click()
        assert received == ["Protocol Visualizer"]

    def test_dismiss_hides_card_and_marks_banner_seen(self):
        # Calls the bound handler directly rather than .click()/.emit(): a
        # QSettings native-format write immediately followed by setVisible()
        # inside a live Qt signal dispatch deadlocks under the -platform
        # offscreen driver once the widget sits in HomePage's full tree
        # (heavy timer/signal graph) — reproduced in isolation, does not
        # repro for a standalone widget or a direct (non-signal) call. The
        # production click path is unaffected (real, non-synthetic delivery);
        # this only works around the offscreen test harness.
        from ui.context_banners import should_show_banner
        page = _make_page()
        assert page._protoviz_nudge_card.isVisibleTo(page)

        page._dismiss_protoviz_nudge()

        assert not page._protoviz_nudge_card.isVisibleTo(page)
        assert should_show_banner("protoviz_home_nudge") is False

    def test_hidden_when_already_seen(self):
        from ui.context_banners import mark_banner_seen
        mark_banner_seen("protoviz_home_nudge")
        page = _make_page()
        assert not page._protoviz_nudge_card.isVisibleTo(page)


def _fresh_alert_scope_keys():
    from PyQt6.QtCore import QSettings
    qs = QSettings("NetSentinel", "NetSentinel")
    qs.remove("banner/alert_model_v3_home_card_seen")
    qs.remove("experimental/alert_model_v3")


class TestAlertScopeCard:
    """Alert model v3, Step 2 — a one-time Home card says device alerts are now
    opt-in and where the switch is. Gone once dismissed or once any device is
    marked (re-checked on every Home showEvent)."""

    def setup_method(self):    _fresh_alert_scope_keys()
    def teardown_method(self): _fresh_alert_scope_keys()

    @staticmethod
    def _with_devices(page, *opt_ins):
        page._store = SimpleNamespace(get_known_devices=lambda: {
            f"aa:00:00:00:00:0{i}": SimpleNamespace(alert_opt_in=o)
            for i, o in enumerate(opt_ins)
        })
        page._refresh_alert_scope_card()

    def test_shown_while_no_device_is_marked(self):
        page = _make_page()
        self._with_devices(page, False, False)
        assert page._alert_scope_card.isVisibleTo(page)

    def test_hidden_once_a_device_is_marked(self):
        page = _make_page()
        self._with_devices(page, False, True)
        assert not page._alert_scope_card.isVisibleTo(page)

    def test_button_opens_devices(self):
        from PyQt6.QtWidgets import QPushButton
        page = _make_page()
        received = []
        page.navigate_to.connect(received.append)
        go = next(b for b in page._alert_scope_card.findChildren(QPushButton)
                  if b.text() == "Choose devices →")
        go.click()
        assert received == ["Devices"]

    def test_dismiss_is_permanent(self):
        # Direct handler call — see TestProtovizNudgeCard on the offscreen deadlock.
        from ui.context_banners import should_show_banner
        page = _make_page()
        self._with_devices(page, False)
        page._dismiss_alert_scope_card()
        assert not page._alert_scope_card.isVisibleTo(page)
        assert should_show_banner("alert_model_v3_home_card") is False
        self._with_devices(page, False)
        assert not page._alert_scope_card.isVisibleTo(page)

    def test_hidden_when_the_v3_model_is_off(self):
        from PyQt6.QtCore import QSettings
        QSettings("NetSentinel", "NetSentinel").setValue("experimental/alert_model_v3", False)
        page = _make_page()
        self._with_devices(page, False)
        assert not page._alert_scope_card.isVisibleTo(page)
