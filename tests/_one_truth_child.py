"""Subprocess child for tests/test_one_truth.py — real Dashboard, real MetricStore.

A Dashboard cannot be built inside pytest (RULE-TP4-DASH); see tests/_lazy_pages_child.py
for the exit-code contract this file follows.
"""
from __future__ import annotations

import os
import sys
import tempfile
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

from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from tests._surfaces import seen as _seen  # noqa: E402

from ui import app_settings as _app_settings  # noqa: E402

_TMP = Path(tempfile.mkdtemp())
_app_settings.settings_path = lambda: _TMP / "NetSentinel_test.ini"

_APP: QApplication | None = None
N = 19


def _build():
    global _APP
    _APP = QApplication.instance() or QApplication(["netsentinel-test", "-platform", "offscreen"])
    from modules.metric_store import MetricStore
    from ui.dashboard import Dashboard

    # The follow-ups below reach the network or start threads; none feeds a count or verdict.
    for name in ("_start_vendor_lookups", "_fetch_wan_ip", "_start_lldp_discovery",
                 "_check_hw_autodetect",
                 "_m1_restart_availability_worker", "_refresh_network_info",
                 "_start_update_check"):
        assert hasattr(Dashboard, name), name
        setattr(Dashboard, name, lambda self, *a, **k: None)
    store = MetricStore(db_path=_TMP / "t.db")
    return Dashboard(store=store), store


def _scan(n=N, high=0):
    from modules.rogue_device import DeviceInfo
    devices = [DeviceInfo(ip=f"192.168.1.{i + 1}", mac=f"3c:64:cf:00:00:{i:02x}",
                          vendor="TP-Link", risk_level="HIGH" if i < high else "CLEAN")
               for i in range(n)]
    return {"devices": devices, "total_count": n, "high_risk_count": high,
            "plain_verdict": "", "gateway_ip": "192.168.1.1"}


def _cycle(rtts):
    from modules.availability_monitor import CycleResult, cycle_payload
    result = CycleResult(ts=int(time.time()))
    result.rtts.update(rtts)
    result.states.update({h: ("UP" if v >= 0 else "DOWN") for h, v in rtts.items()})
    return cycle_payload(result)


def _two_ping_cycles(dash):
    """What one minute brings: the internet worker's cycle, then the LAN worker's."""
    for _ in range(2):
        internet = _cycle({"8.8.8.8": 11.0, "1.1.1.1": 12.0})
        dash._home_page.on_cycle_done(internet)
        dash._overview_page.on_cycle_done(internet)
        # Two phones are asleep and do not answer.
        dash._on_avail_cycle_done(_cycle(
            {f"192.168.1.{i + 1}": (-1.0 if i < 2 else 3.0) for i in range(N)}))
        dash._refresh_pulse_bar()


def _agree(values: dict, expected: str) -> None:
    assert set(values.values()) == {expected}, (expected, values)


def test_every_screen_agrees_after_a_first_scan_and_two_ping_cycles() -> None:
    dash, store = _build()
    dash._refresh_pulse_bar()
    assert _seen(dash)["verdict"]["header"] == "Not assessed", "nothing was checked yet"
    assert "healthy" not in dash._verdict_badge.text().lower()

    dash._on_m1_result(_scan())
    for moment in ("after the scan", "two ping cycles later"):
        if moment != "after the scan":
            _two_ping_cycles(dash)
        seen = _seen(dash)
        print(moment, seen)
        _agree(seen["count"], str(N))
        _agree(seen["verdict"], "All clear")
        _agree(seen["alerts"], "0")
    tile = dash._overview_page._tiles["device_count"]
    assert tile._sub_lbl.text() == "17 responding  ·  2 not answering"
    from ui import styles as _s
    assert _s.RED not in dash._overview_page._hero_devices.styleSheet()
    # A5: the Scan Status tile shows the scan that just ran.
    scan_status = dash._overview_page._tiles["scan_status"]
    assert scan_status._sc_ages[scan_status._sc_keys.index("Devices")].text() != "Never"
    dash.close()


def test_a_real_problem_shows_everywhere_and_clears_everywhere() -> None:
    dash, store = _build()
    dash._on_m1_result(_scan())
    store.record_alert_fired("Host Down", "192.168.1.1", "CRITICAL", "Your router is not answering",
                             rule_type="HOST_DOWN")
    dash._refresh_pulse_bar()
    seen = _seen(dash)
    _agree(seen["verdict"], "Action required")
    _agree(seen["alerts"], "1")

    store.acknowledge_alerts([a["id"] for a in store.get_unacked_alerts()])
    dash._on_alerts_acknowledged()
    seen = _seen(dash)
    _agree(seen["verdict"], "All clear")
    _agree(seen["alerts"], "0")
    dash.close()


def _offline(dash, router_answers=True) -> None:
    """Two thorough checks in a row in which nothing on the internet answered."""
    from modules.internet_state import InternetCheck
    for _ in range(2):
        dash._on_lan_probe(InternetCheck(works=False, router_answers=router_answers))


def _ping(dash, status, *hosts) -> None:
    from modules.network_logger import LogEntry
    for host in hosts or ("8.8.8.8", "1.1.1.1", "google.com"):
        dash._on_log_entry(LogEntry(timestamp="2026-12-24T10:00:00", host=host, status=status,
                                    rtt_ms=12.0 if status == "OK" else -1.0))


def test_without_internet_no_screen_says_all_clear() -> None:
    """A first start without internet: "All clear" on Home and in the header, "Offline" in the
    status bar, "No internet connection detected" above them and "no outages" below."""
    dash, _store = _build()
    dash._check_lan_connectivity = lambda: None        # the answers below stand in for it
    dash.show()
    dash._on_m1_result(_scan())
    dash._nav_rail_go_to("Home")
    _ping(dash, "FAIL")
    assert "Offline" not in dash._pulse_online_lbl.text(), "three lost pings are one lost round"
    assert dash._home_page._live_challenge_banner.isHidden(), "and no reason to alarm anybody"

    _offline(dash)
    home = dash._home_page
    _agree(_seen(dash)["verdict"], "Needs attention")
    _agree(_seen(dash)["internet"], "down")
    assert "no internet connection" in home._health_card._headline_lbl.text()
    assert home._health_card._cta_btn.text() == "Find out why →"
    assert home._stability_card._status_lbl.text() == "No internet connection"
    assert dash._lan_banner.isHidden(), "Home's verdict says it already"
    dash._nav_rail_go_to("Devices")
    dash._refresh_pulse_bar()
    assert not dash._lan_banner.isHidden(), "every other page needs the banner"
    assert "scan your own network" in dash._lan_banner_lbl.text()

    dash._dismiss_lan_banner()
    dash._refresh_pulse_bar()
    assert dash._lan_banner.isHidden(), "it came back every 90 seconds"

    _ping(dash, "OK", "1.1.1.1")
    _agree(_seen(dash)["verdict"], "All clear")
    _agree(_seen(dash)["internet"], "up")
    assert "connection was down" in home._lc_text.text()
    assert not home._live_challenge_banner.isHidden(), "it stays until it was read"
    _offline(dash)
    assert not dash._lan_banner.isHidden(), "a new outage is news again"
    dash.close()


def test_home_and_status_bar_give_the_same_scan_age() -> None:
    """Three minutes after a scan Home alone gave two answers: "3 min ago" and "1m ago"."""
    from ui.nav.labels import NavLabel as L
    dash, _store = _build()
    dash.show()
    dash._on_m1_result(_scan())
    scanned = time.time() - 150
    dash._nav_set_scan_state(L.DEVICES, "fresh", ts=scanned)
    dash._nav_set_scan_state(L.NETWORK_LOGGER, "running", ts=scanned)
    for minutes in (2, 3):
        real, time.time = time.time, (lambda t=scanned + 60 * minutes + 30: t)
        try:
            dash._last_scan_time = scanned
            for page in ("Home", "Dashboard"):
                dash._nav_rail_go_to(page)
                dash._stack.setCurrentWidget(dash._nav_label_to_widget[page])
                dash._refresh_pulse_bar()
        finally:
            time.time = real
        age = f"{minutes} min ago"
        home, tile = dash._home_page, dash._overview_page._tiles["scan_status"]
        centre = [r[1] for r in home._scan_center_row_configs]
        assert dash._pulse_scan_lbl.text() == f"Last scan: {age}"
        assert home._freshness_strip._fs_scan_lbl.text() == f"Last scan: {age}"
        assert home._scan_center_age_labels[centre.index("Devices")].text() == age
        assert tile._sc_ages[tile._sc_keys.index("Devices")].text() == age
        # The logger runs all the time: the Dashboard said "just now", Home "Running".
        assert home._scan_center_age_labels[centre.index("_logger")].text() == "Running"
        assert tile._sc_ages[tile._sc_keys.index("_logger")].text() == "Running"
    dash.close()


def test_a_restart_remembers_the_last_scan() -> None:
    dash, store = _build()
    dash._on_m1_result(_scan(high=1))
    _agree(_seen(dash)["verdict"], "Action required")
    scanned = dash._last_scan_time
    from ui.dashboard import Dashboard
    again = Dashboard(store=store)
    again._restore_cached_scan()
    again._home_page._preload_from_store()
    again._refresh_pulse_bar()
    seen = _seen(again)
    _agree(seen["count"], str(N))
    _agree(seen["verdict"], "Action required")    # the finding outlives the restart
    assert abs(again._last_scan_time - scanned) < 2
    again.close()


def test_the_network_logger_page_shows_what_is_logged() -> None:
    """Its numbers, its live log and Home's "no outages" were updated only by a click on
    "Animate" in the Activity Log, so they stood still while the logger ran."""
    from types import SimpleNamespace

    from modules.network_log_writer import LogEntry, _compute_summary
    from tests._wait import until
    dash, _store = _build()
    dash._check_lan_connectivity = lambda: None
    logged: list = []
    dash._logger_worker = SimpleNamespace(
        isRunning=lambda: True, get_summary=lambda: _compute_summary(list(logged), "log.csv"))

    def one_round(minute: int, status: str) -> None:
        for host in ("8.8.8.8", "1.1.1.1"):
            logged.append(LogEntry(timestamp=f"2026-12-24T10:{minute:02d}:00", host=host,
                                   status=status, rtt_ms=12.0 if status == "OK" else -1.0))
            dash._on_log_entry(logged[-1])

    def number(stat) -> str:
        return dash._find_stat_value(stat).text()

    for minute in range(3):
        one_round(minute, "OK")
    until(lambda: number(dash._log_stat_total) == "6")
    assert number(dash._log_stat_total) == "6"
    assert number(dash._log_stat_avgrtt) == "12 ms" and number(dash._log_stat_outages) == "0"
    assert dash._log_live_table.rowCount() == 6
    assert dash._log_live_table.item(0, 0).text() == "2026-12-24T10:02:00", "newest first"
    assert dash._btn_log_chart.isEnabled()
    assert "no outages" in dash._home_page._mon_status_lbl.text()

    for minute in range(3, 6):
        one_round(minute, "FAIL")
    until(lambda: number(dash._log_stat_total) == "12")
    assert number(dash._log_stat_outages) == "1", "one outage, not one for each address"
    assert "1 outage " in dash._home_page._mon_status_lbl.text()

    # An older log on the page is not overwritten by the running one.
    older = _TMP / "older.csv"
    older.write_text("timestamp,host,rtt_ms,status\n2026-12-01T10:00:00,8.8.8.8,20.0,OK\n",
                     encoding="utf-8")
    dash._show_log_file(older)
    assert number(dash._log_stat_total) == "1" and dash._log_live_table.rowCount() == 1
    one_round(6, "OK")
    until(lambda: "1 outage " not in dash._home_page._mon_status_lbl.text())
    assert number(dash._log_stat_total) == "1" and dash._log_live_table.rowCount() == 1
    dash._btn_log_analyse.click()
    assert number(dash._log_stat_total) == "14" and dash._log_live_table.rowCount() == 14
    dash._logger_worker = None
    dash.close()


def test_nothing_on_the_dark_bars_glares() -> None:
    """In the light theme the header and the status bar each had a bright white line, and the
    status bar a white square in its corner."""
    from tests._bar_contrast import white_strokes
    from ui import styles as _s
    dash, _store = _build()
    dash.resize(1200, 700)
    dash.show()
    for theme in ("Arctic Clean", "Midnight Pro"):
        _s.apply_theme(theme)
        QTest.qWait(100)
        assert white_strokes(dash._app_header) == [], theme
        assert white_strokes(dash._status_bar) == [], theme
    dash.close()


def test_every_text_on_the_dark_bars_can_be_read() -> None:
    """The header and the status bar are dark in the light theme too. "All clear" was 2.9:1
    there, the Scan button 3.3:1."""
    from tests._bar_contrast import too_faint
    from ui import styles as _s
    dash, store = _build()
    dash._check_lan_connectivity = lambda: None
    dash._verdict_badge.show()
    for theme in ("Arctic Clean", "Midnight Pro"):
        _s.apply_theme(theme)
        bar = _s.THEMES[theme]["NAV_BAR"]

        def readable(moment: str) -> None:
            dash._refresh_pulse_bar()
            faint = too_faint(dash._app_header, bar) + too_faint(dash._status_bar, bar)
            assert faint == [], (theme, moment, faint)

        dash._last_scan_time, dash._m1_result = 0, None
        readable("before the first scan")
        dash._on_m1_result(_scan())
        for status in ("OK", "SLOW"):
            _ping(dash, status)
            readable(status)
        _offline(dash)
        readable("offline")
        dash._logger_running = lambda: True
        for severity in ("WARNING", "CRITICAL"):
            store.record_alert_fired("Host Down", severity, severity, "x", rule_type="HOST_DOWN")
            readable(severity)
        store.acknowledge_alerts([a["id"] for a in store.get_unacked_alerts()])
        _ping(dash, "OK")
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
