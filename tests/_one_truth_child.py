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


def _with_its_logger(folder: Path):
    """A Dashboard whose real logger makes a round every few milliseconds, and what app.py attaches to it."""
    from types import SimpleNamespace

    from modules import network_log_writer, network_logger
    from modules.app_health import AppHealth
    from ui.app_health_bridge import attach_surface
    from workers.scan_worker import LoggerWorker
    del LoggerWorker.start      # tests/_hermetic_network.py keeps it from starting; here it asks nobody
    network_logger._ping_once = lambda _host: 12.0
    network_logger._dns_latency_system = lambda domain=None: 12.0
    network_log_writer._default_log_dir = lambda: folder.mkdir(exist_ok=True) or folder
    dash, _store = _build()
    dash._check_lan_connectivity = lambda: None
    dash._app_health = AppHealth()
    attach_surface(dash, dash._app_health)
    dash._log_interval = SimpleNamespace(value=lambda: 0.05)
    return dash


def _logger_seen(dash) -> dict:
    """What every place in the window says about the logger."""
    dash._refresh_pulse_bar()
    dash._home_page._refresh_scan_center()
    home = dash._home_page
    centre = [r[1] for r in home._scan_center_row_configs]
    return {"button": dash._btn_log_start.text(), "home": home._mon_status_lbl.text().split()[0],
            "bar": dash._pulse_logger_lbl.text(), "dot": dash._scan_registry["Network Logger"]["state"],
            "centre": home._scan_center_age_labels[centre.index("_logger")].text(),
            "strip": [row.condition.what for row in home._app_health_strip.rows()]}


RUNS = {"button": "⏹  Stop Logger", "home": "Running", "bar": "⏺  Logging", "dot": "running", "centre": "Running",
        "strip": []}


def test_a_log_that_is_open_in_excel_is_a_line_on_its_page() -> None:
    """The logger ended at the first row that it could not write, and every place said that it runs."""
    from tests._locked_file import open_in_excel
    from tests._wait import until
    dash = _with_its_logger(_TMP / "excel")
    dash._toggle_logger(announce=False)
    page = dash._log_status_lbl
    until(lambda: dash._logger_worker.get_summary() and dash._logger_worker.get_summary().total_pings > 6)
    path = dash._logger_worker.log_file
    with open_in_excel(path):
        until(lambda: "open in another program" in page.text())
        assert page.text().startswith(f"{path.name} is open in another program. "), page.text()
        assert page.text().endswith(" results are kept, and written as soon as the file is free."), page.text()
        assert _logger_seen(dash) == RUNS, _logger_seen(dash)      # it does, and nobody has to do anything
        before = dash._logger_worker.get_summary().total_pings
        until(lambda: dash._logger_worker.get_summary().total_pings > before + 6)
    until(lambda: "Nothing was lost" in page.text())
    assert page.text() == f"Logging to {path.name} again. Nothing was lost."
    dash._toggle_logger(announce=False)
    assert page.text() == "Logger stopped."
    assert len(path.read_text(encoding="utf-8-sig").splitlines()) == 1 + dash._logger_worker.get_summary().total_pings
    dash.close()


def test_a_logger_that_records_nothing_is_called_running_nowhere() -> None:
    from modules import network_log_writer, network_logger
    from tests._locked_file import full_disk
    from tests._wait import until
    folder = _TMP / "full"
    dash = _with_its_logger(folder)
    network_logger.NEW_FILE_AFTER_S = 0.1
    dash._toggle_logger(announce=False)
    page = dash._log_status_lbl
    until(lambda: dash._logger_worker.get_summary() and dash._logger_worker.get_summary().total_pings > 6)
    with full_disk(folder):
        until(lambda: page.text().startswith("No log file can be written"))
        until(lambda: _logger_seen(dash)["strip"])
        seen = _logger_seen(dash)
        assert seen["dot"] == "error" and seen["strip"] == ["The Network Logger is not recording"], seen
        body = dash._home_page._app_health_strip.rows()[0].body_label.text()
        assert body.startswith("No log file can be written, so the results are only in memory. The disk is full."), body
    until(lambda: "Nothing was lost" in page.text())
    until(lambda: not _logger_seen(dash)["strip"])
    assert _logger_seen(dash) == RUNS, _logger_seen(dash)
    dash._toggle_logger(announce=False)
    until(lambda: not dash._logger_worker.isRunning())
    left = [p for p in folder.iterdir() if len(p.read_text(encoding="utf-8-sig").splitlines()) < 2]
    assert not left, "a full disk leaves no empty files behind"

    # Windows does not let it write to Documents: it never starts. Home said "Running · no outages".
    def refused():
        raise PermissionError(13, "Permission denied", "Documents")
    network_log_writer._default_log_dir = refused
    dash._toggle_logger(announce=False)
    until(lambda: "The Network Logger stopped" in page.text())
    assert "The Network Logger stopped" in page.text(), page.text()
    off = _logger_seen(dash)
    assert off["dot"] == "error" and off["centre"] != "Running", off
    assert (off["button"], off["home"], off["bar"]) == ("▶  Start Logger", "Not", "○  Logger off"), off
    dash.close()


def _shown():
    """A Dashboard on screen, without the tour that a new profile starts with: it opens Home."""
    dash, _store = _build()
    dash._check_lan_connectivity = lambda: None
    dash._tour.start_on_first_launch = lambda: None
    dash.show()
    return dash


def _texts(page) -> str:
    """Everything a person can read on this page now."""
    from PyQt6.QtWidgets import QLabel
    return " ".join(lbl.text() for lbl in page.findChildren(QLabel) if lbl.isVisible() and lbl.text())


def test_the_correlator_knows_what_was_measured() -> None:
    """After a scan it went on saying "run scans first", and with no result at all it said "No fault
    was found just now" and "global severity: INFO"."""
    from types import SimpleNamespace

    from modules.network_log_writer import LogEntry, _compute_summary
    from modules.storm_analyser import StormResult
    from tests._wait import go
    from ui.nav.labels import NavLabel as L
    dash = _shown()
    go(dash, L.ROOT_CAUSE_CORRELATOR)
    page = dash._correlator_tab_widget

    def nothing_yet():
        said = _texts(page)
        assert "There is nothing to analyse yet." in said and "What's Wrong?" in said, said
        assert "No fault was found" not in said and "scan" not in said.lower(), said

    nothing_yet()
    dash._run_correlator()
    nothing_yet()
    dash._on_m1_result(_scan())         # a list of devices shows no fault, and no "run a scan" after it
    dash._run_correlator()
    nothing_yet()

    dash._on_m3_result(StormResult(storm_level="CLEAN", plain_verdict="No storm."))     # while the page is open
    said = _texts(page)
    assert "Not analysed yet." in said and "Ready to analyse: Broadcast Storm." in said, said
    assert "No result yet: Rogue Bridge (STP), the Health Check in Network Grade and Network Logger." in said, said

    logged = [LogEntry(timestamp="2026-12-26T10:00:00", host="8.8.8.8", rtt_ms=12.0, status="OK")]
    dash._logger_worker = SimpleNamespace(isRunning=lambda: True, get_summary=lambda: _compute_summary(logged, "x"))
    go(dash, L.HOME)
    go(dash, L.ROOT_CAUSE_CORRELATOR)
    assert "Ready to analyse: Broadcast Storm and Network Logger." in _texts(page), _texts(page)
    dash._run_correlator()
    said = _texts(page)
    assert "No fault was found in these results." in said and "just now" not in said, said
    assert ", from Broadcast Storm and Network Logger." in said, said
    assert "so not part of it: Rogue Bridge (STP) and the Health Check in Network Grade." in said, said

    # A fault, in the app's own words for how bad it is (RULE-A3).
    dash._on_m3_result(StormResult(storm_level="STORM", bcast_per_sec=900.0, plain_verdict="Storm."))
    dash._run_correlator()
    severity = dash._corr_table.item(0, 0).text()
    assert severity in ("Critical", "High"), severity
    what_to_do = dash._corr_table.item(0, 4)
    assert what_to_do.text().split(".")[0] in what_to_do.toolTip(), "cut in the cell, and nowhere in full"
    dash._logger_worker = None
    dash.close()


def test_a_check_that_could_not_listen_says_what_to_do() -> None:
    """"Nothing to list. The line above the table says what the last check found." The line said that
    packet capture did not start, and nobody said what to do about it."""
    from types import SimpleNamespace

    from modules.storm_analyser import StormResult
    from tests._wait import go
    from ui import npcap_banner
    from ui.nav.labels import NavLabel as L
    npcap_banner.platform = SimpleNamespace(system=lambda: "Windows")
    for npcap, admin, words in ((False, False, "npcap.com"), (True, False, "Run as administrator"),
                                (True, True, "network adapter")):
        npcap_banner.is_npcap_available = lambda there=npcap: there
        dash = _shown()
        dash._admin = admin
        for label, page, tell in (
                (L.ROGUE_BRIDGE_STP, "_m2_stack", lambda d: d._on_m2_result(
                    {"error": "no driver", "bpdus": [], "rogue_count": 0,
                     "plain_verdict": "STP scan could not run — packet capture did not start on this PC."})),
                (L.BROADCAST_STORM, "_m3_stack", lambda d: d._on_m3_result(StormResult(storm_level="UNKNOWN")))):
            go(dash, label)
            tell(dash)
            QTest.qWait(50)
            said = _texts(getattr(dash, page))
            assert "Not checked" in said and words in said and "Nothing to list" not in said, (npcap, admin, said)
            assert ("Npcap is required for packet capture." in said) is not npcap, "the link to it is on the page"
        # The next check works: the same table says so, and no longer what to do.
        dash._on_m2_result({"bpdus": [], "rogue_count": 0, "total_bpdus": 0,
                            "plain_verdict": "No STP/BPDU frames detected during the scan window."})
        go(dash, L.ROGUE_BRIDGE_STP)
        said = _texts(dash._m2_stack)
        assert "Nothing to list" in said and "Not checked" not in said, said
        dash.close()
        dash.deleteLater()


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
