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

from PyQt6.QtWidgets import QApplication  # noqa: E402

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
                 "_check_hw_autodetect", "_check_integration_banner",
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


def _seen(dash) -> dict:
    """What the user reads on each surface."""
    home, over = dash._home_page, dash._overview_page
    return {
        "count": {
            "home":       home._devices_card._val_lbl.text(),
            "home_hero":  home._hero_title.text().split()[0],
            "dash_tile":  f'{over._tiles["device_count"]._count_lbl._target:g}',
            "dash_pill":  over._hero_devices.text().split(":")[1].split()[0],
            "status_bar": dash._pulse_devices_lbl.text().split()[1],
            "devices":    dash._kpi_nodes_val.text(),
        },
        "verdict": {
            "header": dash._verdict_badge.text().split(maxsplit=1)[1],
            "home":   home._health_card._headline_lbl.text().split(" — ")[0],
            "quick":  dash._verdict_headline().split(" — ")[0],
        },
        "alerts": {
            "dash_pill":  over._hero_alerts.text().split(":")[1].strip(),
            "status_bar": (dash._pulse_alerts_lbl.text().split()[-1]
                           if not dash._pulse_alerts_lbl.isHidden() else "0"),
            "home_rows":  str(home._ac_alert_rows_lay.count()),
        },
    }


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


def test_home_and_status_bar_give_the_same_scan_age() -> None:
    dash, _store = _build()
    dash._on_m1_result(_scan())
    dash._last_scan_time = time.time() - 150
    dash._refresh_pulse_bar()
    assert dash._pulse_scan_lbl.text() == "Last scan: 2m ago"
    assert dash._home_page._freshness_strip._fs_scan_lbl.text() == "Last scan: 2 min ago"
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


_TESTS = {f.__name__: f for f in (
    test_every_screen_agrees_after_a_first_scan_and_two_ping_cycles,
    test_a_real_problem_shows_everywhere_and_clears_everywhere,
    test_home_and_status_bar_give_the_same_scan_age,
    test_a_restart_remembers_the_last_scan,
)}


if __name__ == "__main__":
    try:
        _TESTS[sys.argv[1]]()
    except BaseException:  # noqa: BLE001 — report ANY failure through the exit code
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)
    os._exit(0)
