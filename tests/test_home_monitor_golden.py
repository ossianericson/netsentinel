"""Golden tests from Phase F5 (session 27): "NetSentinel tells you when your router, a mesh
point, or a device you chose goes offline" was true only after a scan of the same session, and
only for the devices that scan saw. Each test here failed on the code before the session."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest

import modules.availability_monitor as am
from modules.metric_store import MetricStore
from modules.network_environment import left_network
from modules.topology_snapshot import build_snapshot, save_snapshot, seen_behind

DAY = 86_400
NOW = 1_800_000_000
ROUTER, NAS, PHONE, TV = (f"aa:bb:cc:00:00:{n:02x}" for n in (1, 2, 3, 4))
EQUIPMENT = {"192.168.68.1", ROUTER}


@pytest.fixture()
def store(tmp_path):
    s = MetricStore(db_path=str(tmp_path / "m.db"))
    yield s
    s.close()


def _scan(store, ts, *devices):
    """What a scan stores: (mac, ip, name, watched, private address) of each device it saw."""
    for mac, ip, name, watched, private in devices:
        store.upsert_known_device(mac, ip=ip, hostname=name or None, ts=ts, mac_randomized=private)
        if watched:
            store.set_device_alert_opt_in(mac, True)
    snapshot = build_snapshot([{"ip": d[1], "mac": d[0].upper()} for d in devices])
    snapshot.timestamp = datetime.fromtimestamp(ts)
    save_snapshot(snapshot, store)


R = (ROUTER, "192.168.68.1", "router", False, False)
N = (NAS, "192.168.68.20", "nas", True, False)
T = (TV, "192.168.68.30", "tv", False, False)


def _home(store):
    """A router, a watched NAS and a TV, seen by last night's scan."""
    _scan(store, NOW - DAY, R, N, T)


def _always(store, router=ROUTER, equipment=EQUIPMENT):
    return sorted(t.host for t in am.watched_targets(
        store.get_known_devices(), equipment, seen_behind(store, router)))


# ── Which devices ─────────────────────────────────────────────────────────────

def test_the_router_and_the_watched_devices_are_always_checked(store):
    assert _always(store) == []                                         # a first start: no scan yet
    _home(store)
    assert _always(store) == ["192.168.68.1", "192.168.68.20"]          # the TV only after a scan
    assert _always(store, ROUTER.upper().replace(":", "-")) == ["192.168.68.1", "192.168.68.20"]
    nas = next(t for t in am.watched_targets(
        store.get_known_devices(), EQUIPMENT, seen_behind(store, ROUTER)) if t.mac == NAS)
    assert (nas.host, nas.hostname, nas.label) == ("192.168.68.20", "nas", "nas")
    store.upsert_known_device(NAS, hostname="nas")
    _scan(store, NOW, R, T)                                             # it was off by then
    assert _always(store) == ["192.168.68.1", "192.168.68.20"]


def test_one_unreadable_scan_does_not_hide_the_others(store):
    _home(store)
    for bad in ("", "[]", "{}", '{"device_macs": null}', '{"device_macs": [1]}'):
        store.save_topology_snapshot(int(NOW), bad)
    assert _always(store) == ["192.168.68.1", "192.168.68.20"]


def test_a_mesh_point_is_equipment(store):
    _home(store)
    assert "192.168.68.30" in _always(store, equipment=EQUIPMENT | {TV})
    assert "192.168.68.30" in _always(store, equipment=EQUIPMENT | {"192.168.68.30"})


def test_behind_another_router_nothing_from_home_is_checked(store):
    """A laptop at the parents', who have the same router from the same provider: the same
    addresses, and scanned as often as the home network."""
    parents = "dd:dd:dd:00:00:01"
    _home(store)
    assert _always(store, parents) == []                                # never scanned
    assert _always(store, None) == _always(store, "") == []             # router not known yet
    for days in (3, 2, 1):
        _scan(store, NOW - days * DAY + 60, (parents, "192.168.68.1", "router", False, False),
              ("dd:dd:dd:00:00:02", "192.168.68.20", "printer", False, False))
        _scan(store, NOW - days * DAY + 7200, R, N, T)
    assert _always(store, parents) == ["192.168.68.1"]
    assert _always(store) == ["192.168.68.1", "192.168.68.20"]


def test_an_address_belongs_to_the_device_seen_there_last(store):
    _home(store)
    _scan(store, NOW, R, T, (PHONE, "192.168.68.20", "", False, False))
    assert _always(store) == ["192.168.68.1"]
    _scan(store, NOW + 60, R, T, (PHONE, "192.168.68.20", "", True, False))
    assert _always(store) == ["192.168.68.1", "192.168.68.20"]


def test_a_phone_with_a_new_private_address_is_not_offline(store):
    phone = (PHONE, "192.168.68.40", "annas-phone", True, True)
    _scan(store, NOW - DAY, R, phone)
    _scan(store, NOW - DAY // 2, R)
    assert "192.168.68.40" in _always(store)                            # away: that is the point
    _scan(store, NOW, R, ("aa:bb:cc:00:00:99", "192.168.68.41", "annas-phone", False, True))
    assert "192.168.68.40" not in _always(store)                        # back, as another device
    # A name that several phones have ("iPhone") proves nothing.
    _scan(store, NOW + 60, R, ("aa:bb:cc:00:00:98", "192.168.68.42", "annas-phone", False, True))
    assert "192.168.68.40" in _always(store)


# ── The monitor ───────────────────────────────────────────────────────────────

def _monitor(store, monkeypatch, silent=(), **kw):
    asked: list = []
    monkeypatch.setattr(am, "_ping", lambda host: asked.append(host) or (
        -1.0 if host in silent else 2.0))
    return am.AvailabilityMonitor(store=store, **kw), asked


def test_without_a_scan_the_always_checked_devices_are_all_there_is(store, monkeypatch):
    mon, asked = _monitor(store, monkeypatch, always_fn=lambda: [am.TargetConfig("192.168.68.20")])
    assert list(mon.run_cycle().states) == asked == ["192.168.68.20"]   # not 1.1.1.1 and 8.8.8.8
    none, asked = _monitor(store, monkeypatch, always_fn=list)
    assert none.run_cycle().states == {} and asked == []
    plain, asked = _monitor(store, monkeypatch)                         # the internet monitor
    assert len(plain.run_cycle().states) == len(asked) > 0


def test_a_device_the_scan_missed_stays_checked_and_none_is_checked_twice(store, monkeypatch):
    always = [am.TargetConfig("192.168.68.1", mac=ROUTER), am.TargetConfig("192.168.68.20", mac=NAS)]
    mon, asked = _monitor(store, monkeypatch, always_fn=lambda: always)
    mon.set_targets([am.TargetConfig("192.168.68.1", mac=ROUTER.upper()), am.TargetConfig("192.168.68.30")])
    mon.run_cycle()
    assert asked == ["192.168.68.1", "192.168.68.30", "192.168.68.20"]
    asked.clear()
    mon.set_targets([am.TargetConfig("192.168.68.77", mac=NAS)])           # it has a new address
    mon.run_cycle()
    assert asked == ["192.168.68.77", "192.168.68.1"]


def test_a_failing_lookup_costs_no_cycle(store, monkeypatch):
    def broken(): raise OSError("database is locked")
    mon, asked = _monitor(store, monkeypatch, targets=[am.TargetConfig("192.168.68.30")],
                          always_fn=broken)
    assert mon.run_cycle().states == {"192.168.68.30": "UP"}


def test_a_scan_belongs_to_the_network_it_ran_on(store, monkeypatch):
    """The laptop goes to a friend with the same address range and comes home again."""
    mon, asked = _monitor(store, monkeypatch, always_fn=list)
    home = [am.TargetConfig("192.168.68.20"), am.TargetConfig("192.168.68.30")]
    mon.set_targets(home)                       # the scan was faster than the network info
    mon.set_network(ROUTER)
    mon.set_network("")                         # unknown for a moment
    mon.set_network(ROUTER)
    assert len(mon.run_cycle().states) == 2
    mon.set_network("dd:dd:dd:00:00:01")
    assert mon.run_cycle().states == {}
    mon.set_targets([am.TargetConfig("192.168.68.5")])                     # a scan there
    mon.set_network(ROUTER.upper())
    assert list(mon.run_cycle().states) == ["192.168.68.20", "192.168.68.30"]
    mon.set_network("dd-dd-dd-00-00-01")
    assert list(mon.run_cycle().states) == ["192.168.68.5"]


# ── In the app ────────────────────────────────────────────────────────────────

INFO = {"gateway": "192.168.68.1", "gateway_mac": ROUTER,
        "local_ips": [{"ip": "192.168.68.10", "mask": "255.255.255.0"}]}


@pytest.fixture()
def page(store, qt_app, monkeypatch):
    """The part of the Dashboard that owns the home monitor, with a worker that never starts."""
    from ui.scan_wiring import ScanResultMixin
    from workers.availability_worker import AvailabilityWorker
    from PyQt6.QtCore import QObject
    running: set = set()
    monkeypatch.setattr(AvailabilityWorker, "start", lambda self: running.add(self))
    monkeypatch.setattr(AvailabilityWorker, "isRunning", lambda self: self in running)
    monkeypatch.setattr(am, "_ping", lambda host: -1.0 if host == "192.168.68.20" else 2.0)
    monkeypatch.setattr(am, "_ping_jitter", lambda host: (2.0, 0.1))

    class Page(ScanResultMixin, QObject):
        pass
    p = Page()
    p._store, p._net_info, p._mesh_units, p._device_baselines = store, INFO, None, None
    p.cycles, p.alerts = [], []
    p._on_avail_cycle_done, p._alert_cycle_handler = p.cycles.append, p.alerts.append
    return p


def _cycle(page):
    page._avail_worker._monitor._lan_check = None
    return page._avail_worker._monitor.run_cycle().states


def test_the_home_monitor_starts_without_a_scan(page, store):
    _home(store)
    page._m1_restart_availability_worker({})
    assert _cycle(page) == {"192.168.68.1": "UP", "192.168.68.20": "DOWN"}
    assert page._avail_worker.isRunning()
    page._avail_worker.cycle_done.emit({"ts": 1})
    assert page.alerts == page.cycles == [{"ts": 1}]


def test_a_scan_while_the_watched_device_is_off_keeps_it(page, store):
    """Press Scan after "NAS went offline": it was forgotten, so "back online" never came."""
    _home(store)
    page._m1_restart_availability_worker({})
    page._m1_restart_availability_worker({"devices": [
        {"ip": "192.168.68.1", "mac": ROUTER}, {"ip": "192.168.68.30", "mac": TV}]})
    assert _cycle(page) == {
        "192.168.68.1": "UP", "192.168.68.30": "UP", "192.168.68.20": "DOWN"}
    page._m1_restart_availability_worker({"devices": []})        # nothing found proves nothing
    assert len(_cycle(page)) == 3


def test_a_device_watched_since_a_minute_is_checked(page, store):
    _home(store)
    page._m1_restart_availability_worker({})
    store.set_device_alert_opt_in(TV, True)
    assert "192.168.68.30" in _cycle(page)
    store.set_device_alert_opt_in(TV, False)
    assert "192.168.68.30" not in _cycle(page)


def test_the_network_info_that_comes_later_is_used(page, store):
    _home(store)
    page._net_info = {}
    page._m1_restart_availability_worker({})
    assert _cycle(page) == {}
    page._net_info = INFO
    page._home_monitor_follows(INFO)
    assert len(_cycle(page)) == 2
    assert page._avail_worker._monitor.jitter_hosts == {"192.168.68.1"}


def test_newer_names_add_no_device(page, store):
    """Mesh data names the devices later. Before the first scan the list is the stored one, and
    after a move it is from another network."""
    _home(store)
    page._m1_restart_availability_worker({})
    worker = page._avail_worker
    named = am.scan_targets([{"ip": "192.168.68.30", "mac": TV, "hostname": "living-room"},
                             NS(ip="192.168.68.66", mac="", hostname="", vendor="x"), {"mac": TV}])
    assert [(t.host, t.mac, t.label) for t in named] == [
        ("192.168.68.30", TV, "living-room"), ("192.168.68.66", None, "192.168.68.66")]
    worker.rename_targets(named)
    assert sorted(_cycle(page)) == ["192.168.68.1", "192.168.68.20"]
    page._m1_restart_availability_worker({"devices": [{"ip": "192.168.68.30", "mac": TV}]})
    worker.rename_targets(named)
    assert sorted(_cycle(page)) == ["192.168.68.1", "192.168.68.20", "192.168.68.30"]
    assert store.query_device_state_history("192.168.68.30", hours=1)[-1].hostname == "living-room"


# ── Which network this PC is on ───────────────────────────────────────────────

def _addresses(*ips):
    return {f"if{n}": [NS(address=ip)] for n, ip in enumerate(ips)}


@pytest.mark.parametrize("has, left", [
    (("192.168.68.10", "fe80::1"), False),
    (("192.168.68.10", "10.8.0.2"), False),                 # a VPN on top of the home network
    (("10.1.2.3",), True),                                  # at work
    (("192.168.68.77",), True),                             # the same addresses, another place
    (("169.254.3.4", "172.17.0.1"), True),                  # the Wi-Fi is gone, Docker is not
])
def test_a_laptop_that_was_taken_elsewhere(has, left):
    info = {**INFO, "local_ips": INFO["local_ips"] + [{"ip": "172.17.0.1", "mask": "255.255.0.0"}]}
    assert left_network(info, _addresses(*has)) is left


def test_macos_reads_no_mask():
    info = {**INFO, "local_ips": [{"ip": "192.168.68.10", "mask": ""}]}
    assert left_network(info, _addresses("10.1.2.3"))
    assert not left_network(info, _addresses("192.168.68.10"))


def test_unknown_is_no_move():
    assert not left_network({}, _addresses("10.1.2.3"))
    assert not left_network({"gateway": None, "local_ips": []}, _addresses("10.1.2.3"))
    assert not left_network({**INFO, "local_ips": []}, _addresses("10.1.2.3"))


def test_the_network_info_is_read_again_after_a_late_wifi_or_a_move(page, monkeypatch):
    read: list = []
    page._refresh_network_info = lambda: read.append(1)
    now = {"ip": "192.168.68.10"}
    monkeypatch.setattr("modules.utils.get_local_ip", lambda: now["ip"])
    monkeypatch.setattr("modules.network_environment.left_network",
                        lambda info: bool(info.get("gateway")) and now["ip"].startswith("10.1."))

    def minutes(n, ip, info):
        now["ip"], page._net_info = ip, info
        read.clear()
        for _ in range(n):
            page._notice_network_change()
        return len(read)

    assert minutes(9, "192.168.68.10", INFO) == 0           # nothing new
    assert minutes(9, "10.8.0.2", INFO) == 0                # a VPN
    assert minutes(9, "127.0.0.1", {}) == 0                 # no connection at all
    assert minutes(1, "192.168.68.10", {}) == 1             # the Wi-Fi came up after the start
    assert minutes(1, "10.1.2.3", INFO) == 1                # taken elsewhere
    no_router = {"gateway": None, "gateway_mac": None, "local_ips": [{"ip": "10.9.9.9"}]}
    assert minutes(9, "10.9.9.9", no_router) == 3           # never every minute for good


# ── The wiring ────────────────────────────────────────────────────────────────

def test_new_network_info_reaches_the_home_monitor(qt_app):
    from ui.tabs_network import _NetworkTabsMixin
    window = MagicMock()
    window._router_links_layout.count.return_value = 0
    _NetworkTabsMixin._update_net_info_ui(window, INFO)
    window._home_monitor_follows.assert_called_once_with(INFO)


def test_the_internet_monitor_looks_for_another_network_once_a_minute(monkeypatch):
    import app
    monkeypatch.setattr("PyQt6.QtCore.QTimer", MagicMock())
    window = MagicMock()
    window._cert_page._load_targets.return_value = []
    window._service_page._load_targets.return_value = []
    app._wire_monitoring(window, MagicMock(), MagicMock(), MagicMock(), MagicMock(),
                         MagicMock(), MagicMock())
    window._alert_cycle_handler({"states": {}, "rtts": {}})              # the home monitor's cycle
    assert not window._notice_network_change.called
    window._alert_cycle_handler({"states": {}, "rtts": {}, "internet": True})
    window._notice_network_change.assert_called_once_with()


def test_the_app_starts_the_home_monitor_after_its_alerts_are_wired():
    from pathlib import Path
    source = (Path(__file__).resolve().parent.parent / "app.py").read_text(encoding="utf-8")
    start = source.index("window._m1_restart_availability_worker({})")
    assert source.index("    _wire_monitoring(window,") < start
    assert source.index("window._restore_cached_scan()") < start < source.index("ret = app.exec()")


def test_the_dashboard_tile_waits_for_a_scan():
    from ui.dashboard import Dashboard
    for result, told in ((None, 0), ({"from_cache": True}, 0), ({"devices": []}, 1)):
        window = MagicMock(_m1_result=result)
        Dashboard._on_avail_cycle_done(window, {"states": {"192.168.68.1": "UP"}, "rtts": {}})
        assert window._overview_page.on_device_states.call_count == told
        assert window._mqtt_page.on_uptime_state.called and window._ha_page.on_availability_update.called
