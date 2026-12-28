"""Subprocess child for tests/test_first_result.py — from launch to the first results.

A Dashboard cannot be built inside pytest (RULE-TP4-DASH); see tests/_lazy_pages_child.py
for the exit-code contract this file follows.
"""
from __future__ import annotations

import os
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests._hermetic_qsettings import install as _install_hermetic_qsettings  # noqa: E402

_install_hermetic_qsettings()   # RULE-T8

from tests._hermetic_keyring import install as _install_hermetic_keyring  # noqa: E402

_install_hermetic_keyring()     # RULE-T8

from tests._hermetic_network import install as _install_hermetic_network  # noqa: E402

_install_hermetic_network()     # no live speed-test server fetch (trust week S9)

from tests import _first_session_child as _session  # noqa: E402
from tests import _one_truth_child as _base  # noqa: E402
from tests._wait import arrived, go, until  # noqa: E402

from PyQt6.QtCore import QPoint, QSettings, Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QLabel, QPushButton  # noqa: E402

from ui.nav.labels import NavLabel as L  # noqa: E402

_build, _menu = _session._build, _session._menu


def _panel(page):
    """(title, what it shows, why, button) of the empty-page panel now showing on *page*."""
    from ui.widgets.empty_state_card import EmptyStateCard
    cards = [c for c in page.findChildren(EmptyStateCard) if c.isVisibleTo(page)]
    if not cards:
        return None
    texts = [lbl.text() for lbl in cards[0].findChildren(QLabel)]
    return texts[1], texts[3], texts[5], cards[0].findChild(QPushButton)


def _open(dash, label):
    go(dash, label)
    return dash._nav_label_to_widget[label]


class _Worker:
    """Stands in for the Network Logger's thread."""
    log_file = None
    running = True

    def isRunning(self):
        return self.running

    def get_summary(self):
        return {}


# ── Last page: the app opens on Home ─────────────────────────────────────────

def test_the_app_opens_on_home_with_the_matching_menu() -> None:
    from ui.app_settings import settings_path
    _base.QApplication.instance() or _base.QApplication(["t", "-platform", "offscreen"])
    qs = QSettings(str(settings_path()), QSettings.Format.IniFormat)
    qs.setValue("nav/last_section", "Monitor")
    qs.setValue("nav/last_page", str(L.UPTIME_SLA))
    qs.sync()
    dash, _ = _build()
    assert dash._nav_current_page_label == L.HOME
    assert _menu(dash) == ("Getting Started", [L.HOME])
    dash.close()


def test_pinning_a_page_leaves_the_user_where_they_are() -> None:
    dash, _ = _build()
    go(dash, L.DEVICES)
    dash._nav_rail_toggle("Monitor")        # browsing for something to pin
    until(lambda: arrived(dash))
    dash._on_rail_pin_toggle(str(L.UPTIME_SLA), True)
    QTest.qWait(400)                        # and nothing moves them
    assert dash._nav_current_page_label == L.DEVICES
    assert dash._nav_open_section == "Monitor"
    dash.close()


# ── Messages that were not true ──────────────────────────────────────────────

def test_home_knows_that_the_logger_runs() -> None:
    dash, _ = _build()
    home = dash._home_page
    dash._on_m1_result(_base._scan())
    dash._refresh_pulse_bar()
    assert not home._monitoring_nudge.isHidden()
    dash._logger_worker = _Worker()         # started by itself; no log source is switched on
    dash._refresh_pulse_bar()
    assert home._monitoring_nudge.isHidden(), "Monitoring is off. — while the logger runs"
    assert home._pill_logger.text().startswith("●")
    assert not any("monitored" in s["text"] for s in home._suggestions_all)
    dash._logger_worker.running = False
    dash._refresh_pulse_bar()
    assert not home._monitoring_nudge.isHidden()
    dash._logger_worker = None
    dash.close()


def test_a_certificate_check_with_nothing_to_check_gives_no_grade() -> None:
    import app
    dash, _ = _build()
    app._wire_cross_page(dash)
    dash._nav_set_scan_state(L.EXPOSED_TO_INTERNET, "fresh", ts=time.time())
    dash._cert_page.on_check_done([])
    dash._on_tls_check_done([])
    assert dash._scan_registry[L.TLS_EXPOSURE]["state"] == "never"
    page = _open(dash, L.SECURITY_OVERVIEW)
    assert page._grade_ring._grade == "–", page._grade_ring._grade
    assert page._grade_verdict_lbl.text() == "No grade yet. Run a port scan to get one."
    # A check that could not run is no clean result either.
    dash._nav_set_scan_state(L.CVE_LOOKUP, "error", error="x")
    page._load_data()
    assert page._grade_ring._grade == "–", page._grade_ring._grade
    dash.close()


def test_the_values_of_last_night_are_shown_and_not_taken_for_new_ones() -> None:
    """Until modem and mesh answer, the pages show what the last run saw. At every start that went
    into the history as measured just then, and an alert could come from it."""
    from modules.network_infrastructure import hw_state
    from ui.dashboard import Dashboard
    from ui.widgets import hub_helpers
    from workers.plugin_polling_worker import PluginPollingWorker
    PluginPollingWorker.run = lambda self: None         # neither of the two answers
    Dashboard._save_mesh_enrichment_cache = lambda self: None   # or the next test starts with this mesh
    QSettings("NetSentinel", "NetSentinel").setValue("logging/modem_enabled", True)
    plugins = Path(__file__).resolve().parent.parent / "plugins"
    night = time.time() - 26 * 3600
    seen = {
        "zte": ({"name": "ZTE MC889", "type": "modem", "ip": "192.168.254.1"},
                {"wan_ip": "100.64.0.9", "extra": {"network_type": "NR5G", "nr5g_rsrp_dbm": -74.0}}, []),
        "deco": ({"name": "TP-Link Deco", "type": "router", "ip": "192.168.68.1"},
                 {"extra": {"nodes": [{"name": "Attic", "ip": "192.168.68.2", "mac": "aa:bb:cc:dd:ee:02",
                                       "role": "slave", "online": False}]}},
                 [{"mac": "3c:22:fb:aa:bb:02", "ip": "192.168.68.20", "hostname": "annas-iphone"}]),
    }
    hub_helpers._save_instances([{"id": i, "path": str(plugins / f"{i}_plugin.py"), "ip": seen[i][0]["ip"],
                                  "name": seen[i][0]["name"]} for i in seen])
    for i, (info, status, clients) in seen.items():
        hub_helpers._save_last_result(i, {"info": info, "status": status, "clients": clients, "_ts": night})
    dash, store = _build()
    until(lambda: dash._last_modem_data and len(dash._hardware_integration_page._poll_workers) == 2)
    QTest.qWait(200)
    assert dash._last_modem_data["nr5g_rsrp_dbm"] == -74.0
    assert [c["hostname"] for c in dash._plugin_enrichments["deco"].values()] == ["annas-iphone"]
    when = time.strftime("Last updated: %Y-%m-%d %H:%M", time.localtime(night))
    assert [p._ts_lbl.text().startswith(when) for p in dash._plugin_pages.values()] == [True, True]
    assert store.query_modem_signal_log(hours=48) == [] and store.query_mesh_signal_log(hours=48) == []
    assert [e for e in dash._log_hub_page._entries if e["source_key"] in ("plugin", "modem")] == []
    # A speed test takes the modem's signal from here.
    assert hw_state.modem_signal["from_last_run"] and hw_state.modem_signal["ts"] == int(night)
    dash.close()


# ── Empty pages: what they will show, and the one button that fills them ─────

_PANELS = {
    L.SECURITY_OVERVIEW: (
        "No security checks yet",
        "A summary of your security checks and anything you should fix.",
        "Finds weak spots before someone else does.", "Run Security Check"),
    L.NETWORK_GRADE: (
        "No network grade yet",
        "A grade from A to F for speed, delay, stability and device safety, with what to improve.",
        "Shows what to fix first.", "Scan & Grade"),
    L.DEVICES: (
        "No devices found yet",
        "Every device on your network, with its name, address and maker.",
        "You can spot a device that should not be there.", "Scan Network"),
    L.DEVICE_RISK_SCORE: (
        "No risk scores yet",
        "A risk score for each device, with the reason and how to lower it.",
        "Shows which device to fix first.", "Score My Devices"),
    L.CVE_LOOKUP: (
        "No known weaknesses checked yet",
        "Published security flaws (CVEs) in the software a port scan finds on your devices.",
        "Most of these flaws are fixed by an update.", "Open Port Scan →"),
    L.DHCP_ROGUE_MONITOR: (
        "No DHCP servers checked yet",
        "Which devices hand out network addresses. Normally only your router does.",
        "A second one can break or redirect your connection.", "Check Now"),
    L.TLS_EXPOSURE: (
        "No certificates monitored yet",
        "When the security certificates of the sites and devices you add expire, "
        "and who issued them.",
        "An expired certificate makes a site show a security warning.", "Add Host"),
}


def test_every_empty_page_says_what_it_will_show() -> None:
    dash, _ = _build()
    for label, expected in _PANELS.items():
        panel = _panel(_open(dash, label))
        assert panel is not None, f"{label}: no panel"
        assert (*panel[:3], panel[3].text().replace("&&", "&")) == expected, label
    dash.close()


def test_os_detection_speaks_plainly() -> None:
    dash, _ = _build()
    assert dash._os_status.text() == (
        "Works out which operating system each device runs. Scan your network first, "
        "or enter addresses below.")
    assert dash._os_hosts_input.placeholderText() == "Leave blank to check every device found"
    texts = " ".join(lbl.text() for lbl in dash._os_stack.findChildren(QLabel))
    assert "M1" not in texts and "TTL" not in texts, texts
    dash.close()


def test_a_scan_fills_the_devices_and_not_the_grade() -> None:
    dash, _ = _build()
    page = _open(dash, L.DEVICES)
    dash._m1_stream_device_row({"ip": "192.168.1.1", "mac": "3c:64:cf:00:00:00"})
    assert _panel(page) is None, "the first device is found and the page says there is none"
    dash._on_m1_result(_base._scan())
    assert _panel(page) is None
    assert _panel(_open(dash, L.NETWORK_GRADE)) is not None, "dashes instead of a grade"
    page = _open(dash, L.DEVICE_RISK_SCORE)
    _panel(page)[3].click()                 # the devices are known: no second scan
    assert not dash._is_scanning and _panel(page) is None
    assert dash._recon_risk_table.rowCount() == _base.N
    dash.close()


def test_the_device_list_starts_with_the_router_and_fits_a_small_screen() -> None:
    """Sorted as text and backwards, the router came last; at 1280 px the verdict was cut off."""
    QSettings("NetSentinel", "NetSentinel").setValue("ui/onboarding_v2_done", True)   # no tour
    dash, _ = _build()
    dash.resize(1280, 672)
    dash.show()
    dash._on_m1_result(_base._scan())
    _open(dash, L.DEVICES)
    table = dash._m1_table
    shown = [table.item(r, 0).text() for r in range(table.rowCount())]
    assert shown == [f"192.168.1.{n + 1}" for n in range(_base.N)], shown[:3]
    assert dash._nav_flyout.is_open, "the menu takes its room"

    def out_of_sight() -> int:
        return table.horizontalScrollBar().maximum()
    until(lambda: not out_of_sight())
    widths = [table.columnWidth(c) for c in range(table.columnCount()) if not table.isColumnHidden(c)]
    assert not out_of_sight(), (f"the last column is {out_of_sight()} px out of sight: {widths} in "
                                f"{table.viewport().width()} px, menu {dash._nav_flyout.width()} px")
    dash.close()


def test_the_verdict_stays_in_view_when_the_room_shrinks_after_the_page_opened() -> None:
    """A scroll bar appears, the menu slides in: on a fast PC the columns were fitted before that,
    once, and the last one ended out of sight (found by the Windows run 51551124600)."""
    QSettings("NetSentinel", "NetSentinel").setValue("ui/onboarding_v2_done", True)   # no tour
    dash, _ = _build()
    dash.resize(1300, 672)
    dash.show()
    dash._on_m1_result(_base._scan())
    _open(dash, L.DEVICES)
    dash.resize(1280, 672)
    table = dash._m1_table
    until(lambda: not table.horizontalScrollBar().maximum())
    assert not table.horizontalScrollBar().maximum()
    dash.close()


def _devices_on_a_wide_window():
    """Devices has been open for a while: whatever happens once at the start is over."""
    QSettings("NetSentinel", "NetSentinel").setValue("ui/onboarding_v2_done", True)   # no tour
    dash, _ = _build()
    dash.resize(1600, 800)
    dash.show()
    dash._on_m1_result(_base._scan())
    _open(dash, L.DEVICES)
    QTest.qWait(1500)
    table = dash._m1_table
    assert not table.horizontalScrollBar().maximum()
    return dash, table, [table.columnWidth(c) for c in range(table.columnCount() - 2)]


def test_the_columns_follow_the_window_for_as_long_as_it_is_open() -> None:
    """They were fitted three times in the first second and never again."""
    dash, table, at_first = _devices_on_a_wide_window()
    dash.resize(1280, 672)
    until(lambda: not table.horizontalScrollBar().maximum() and table.columnWidth(8) >= 100)
    assert not table.horizontalScrollBar().maximum()
    assert table.columnWidth(8) >= 100, "the verdict is a sliver"
    assert table.columnWidth(3) < at_first[3]
    dash.resize(1600, 800)
    until(lambda: table.columnWidth(3) == at_first[3])
    assert [table.columnWidth(c) for c in range(len(at_first))] == at_first, "the room came back"
    dash.close()


def test_a_width_the_user_set_is_left_alone() -> None:
    dash, table, _widths = _devices_on_a_wide_window()
    header = table.horizontalHeader()
    edge = header.sectionViewportPosition(3) + header.sectionSize(3) - 1
    start = header.viewport().mapTo(dash, QPoint(edge, header.height() // 2))
    window, left, none = dash.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    QTest.mouseMove(window, start)
    QTest.mousePress(window, left, none, start)
    for step in (10, 25, 40):
        QTest.mouseMove(window, start + QPoint(step, 0))
    QTest.mouseRelease(window, left, none, start + QPoint(40, 0))
    by_hand = table.columnWidth(3)
    assert by_hand > _widths[3] + 20, "the edge was not dragged"
    dash.resize(1280, 672)
    QTest.qWait(600)
    assert table.columnWidth(3) == by_hand
    dash.close()


def test_the_verdict_is_in_view_when_the_devices_come_to_an_open_page() -> None:
    """The user opens Devices while the first scan runs: the list replaces the empty page there."""
    QSettings("NetSentinel", "NetSentinel").setValue("ui/onboarding_v2_done", True)   # no tour
    dash, _ = _build()
    dash.resize(1280, 672)
    dash.show()
    _open(dash, L.DEVICES)
    table = dash._m1_table
    assert not table.isVisible()
    QTest.qWait(1000)
    dash._on_m1_result(_base._scan())
    until(lambda: table.isVisible() and not table.horizontalScrollBar().maximum())
    assert table.isVisible() and not table.horizontalScrollBar().maximum()
    dash.close()


def test_the_buttons_that_need_a_scan_start_one_and_finish() -> None:
    from ui.dashboard import Dashboard
    import workers.scan_worker as sw
    sw.PreScanWorker = _session._FakePreScan
    answers = [False, False, True]
    Dashboard._maybe_confirm_scan_environment = lambda self: answers.pop(0)
    dash, _ = _build()
    graded = []
    dash._run_benchmark = lambda: graded.append(1)
    for label in (L.NETWORK_GRADE, L.DEVICE_RISK_SCORE):
        page = _open(dash, label)
        _panel(page)[3].click()
        assert _panel(page) is not None, f"{label}: cancelled, and it still says it is scanning"
    assert not dash._is_scanning
    page = _open(dash, L.DEVICE_RISK_SCORE)
    _panel(page)[3].click()
    assert dash._is_scanning and dash._risk_status.text() == "Scanning your network…"
    assert _panel(page) is None
    dash._on_m1_result(_base._scan())
    dash._active_count = 1
    dash._on_worker_done()
    assert dash._recon_risk_table.rowCount() == _base.N
    assert not graded, "the cancelled grade came back with another page's scan"
    dash.close()


def test_a_scan_that_fails_brings_the_panel_back() -> None:
    from ui.dashboard import Dashboard
    import workers.scan_worker as sw
    sw.PreScanWorker = _session._FakePreScan
    Dashboard._maybe_confirm_scan_environment = lambda self: True
    dash, _ = _build()
    for label in (L.NETWORK_GRADE, L.DEVICE_RISK_SCORE):
        page = _open(dash, label)
        _panel(page)[3].click()
        assert _panel(page) is None
        dash._on_prescan_error("no adapter")
        assert _panel(page) is not None, f"{label}: still says it is scanning"
    dash.close()


def test_one_button_runs_the_security_check() -> None:
    dash, _ = _build()
    ran = []
    dash._run_risk_scorer = lambda: ran.append("risk")

    def _exposure():
        ran.append("exposure")
        dash._nav_set_scan_state(L.EXPOSED_TO_INTERNET, "running")
    dash._start_exposure_check = _exposure
    page = _open(dash, L.SECURITY_OVERVIEW)
    _panel(page)[3].click()
    assert ran == ["risk", "exposure"]
    assert _panel(page) is None, "the page follows as soon as a check runs"
    dash.close()


def test_the_security_page_never_hides_an_alert_or_a_schedule() -> None:
    dash, store = _build()
    page = _open(dash, L.SECURITY_OVERVIEW)
    assert _panel(page) is not None
    page._posture_checks["arp_watch"].setChecked(True)
    page._load_data()
    assert _panel(page) is None, "a schedule that is on must stay reachable"
    page._posture_checks["arp_watch"].setChecked(False)
    page._load_data()
    assert _panel(page) is not None
    page._load_unacked_alerts = lambda: setattr(page, "_unacked_alerts", [{
        "id": 1, "ts": time.time(), "rule_name": "x", "rule_type": "GATEWAY_HIJACK",
        "severity": "CRITICAL", "host": "192.168.1.1", "message": "m"}])
    page._load_data()
    assert _panel(page) is None, "the badge points here"
    dash.close()


def test_the_other_buttons_do_what_they_say() -> None:
    dash, _ = _build()
    checks = []
    _panel(_open(dash, L.CVE_LOOKUP))[3].click()
    until(lambda: arrived(dash, L.PORT_SCAN_TCP))
    assert dash._nav_current_page_label == L.PORT_SCAN_TCP

    import workers.scan_worker as sw
    sw.DHCPDetectorWorker.start = lambda self: checks.append("start")
    page = _open(dash, L.DHCP_ROGUE_MONITOR)
    _panel(page)[3].click()
    assert checks == ["start"] and _panel(page) is None

    scans = []
    dash._start_full_scan = lambda: scans.append(1)
    page = _open(dash, L.TLS_EXPOSURE)
    button = _panel(page)[3]
    button.click()                          # nothing typed yet
    assert _panel(page) is not None and page._configured == []
    from PyQt6.QtWidgets import QLineEdit
    field = next(e for e in page.findChildren(QLineEdit)
                 if e.placeholderText().startswith("Hostname  "))
    sent = []
    page.certs_changed.connect(sent.append)
    field.setText("example.com")
    button.click()
    assert _panel(page) is None and [t.host for t in sent[0]] == ["example.com"]
    assert scans == [], "adding a host is not a network scan"
    dash.close()


_TESTS = {n: f for n, f in globals().items() if n.startswith("test_")}


if __name__ == "__main__":
    try:
        _TESTS[sys.argv[1]]()
    except BaseException:  # noqa: BLE001 — report ANY failure through the exit code
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)
    os._exit(0)
