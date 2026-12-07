"""
Alert model v3 — end to end, without real hardware (RULE-ALERT3).

Replaces the "power two devices off for ten minutes" live check (audit doc
acceptance criteria 2 and 3) at the owner's request: the same outage, played
through the real path the app wires, with only the ping and the clock faked.

    set_device_alert_opt_in()        the Devices right-click "Alert me if this device goes down"
    AvailabilityMonitor.run_cycle()  real classification, real device_state writes
    AlertEngine.evaluate_cycle()     wired as app.py wires it (v3 + signal_quality_v2)
    persist_alert()                  real alert_fired rows
    NotificationRouter.dispatch()    real class-based pop-up decision

The rule under test, in the owner's words: a device alert fires only for a
device the user asked about — plus the router and mesh nodes the app actually
knows (decision D1, kept on 2026-12-07).
"""
from __future__ import annotations

import re
import time
from types import SimpleNamespace

import pytest

import modules.availability_monitor as am
from modules.alert_engine import AlertEngine
from modules.alert_suppressor import default_enabled, network_equipment_ids
from modules.device_admin import set_device_alert_opt_in
from modules.device_baseline import DeviceBaselines
from modules.evidence import DEFAULT_MIN_CONSECUTIVE
from modules.metric_store import MetricStore
from modules.notification_router import NotificationRouter, ToastChannel
from modules.scan_persistence import persist_alert

pytestmark = pytest.mark.integration

NAS_IP, NAS_MAC = "192.168.68.20", "aa:bb:cc:00:00:20"
TV_IP, TV_MAC = "192.168.68.51", "aa:bb:cc:00:00:51"
GW_IP, GW_MAC = "192.168.68.1", "aa:bb:cc:00:00:01"
CYCLE_S = 60
UP_RTT = 5.0


class _Rig:
    """The app's alert pipeline on a temporary database. Only ping and clock are fake."""

    def __init__(self, tmp_path, monkeypatch, *, all_device_rules_on: bool = False):
        self.store = MetricStore(db_path=tmp_path / "e2e.db")
        self.now = int(time.time()) - 2 * 3600       # inside get_alert_history's window
        seen = self.now - 600
        self.store.upsert_known_device(NAS_MAC, ip=NAS_IP, hostname="nas-01",
                                       device_type="NAS", ts=seen)
        self.store.update_device_ha_info(NAS_MAC, custom_name="Office NAS")
        self.store.upsert_known_device(TV_MAC, ip=TV_IP, hostname="Living-room TV",
                                       device_type="Smart TV", ts=seen)
        self.store.upsert_known_device(GW_MAC, ip=GW_IP, hostname="router",
                                       device_type="Router / Gateway", ts=seen)

        # app.py: rules from the defaults (no saved switches after the D3 reset).
        self.engine = AlertEngine(store=self.store)
        rules = self.engine.get_rules()
        for r in rules:
            r.enabled = True if all_device_rules_on else default_enabled(r.name)
        self.engine.set_rules(rules)

        # app.py: router, pop-ups on (the user turned desktop notifications on).
        self.toasts: list = []
        self.router = NotificationRouter()
        self.router.set_channels([ToastChannel(enabled=True)])
        self.router.set_toast_callback(self.toasts.append)
        self.engine.set_on_alert(self.router.dispatch)
        self.engine.set_alert_scope_checker(self.store.is_device_alert_in_scope)

        # app.py: signal_quality_v2 block (ON in the owner's install).
        self.engine.set_device_tier_provider(self.store.get_device_importance_tier)
        self.engine.set_availability_edge_trigger(DEFAULT_MIN_CONSECUTIVE)
        self.engine.set_duplicate_outage_suppression(True)
        baselines = DeviceBaselines(self.store,
                                    default_degraded_ms=am.DEFAULT_DEGRADED_THRESHOLD)

        # app.py: alert model v3 block.
        net_info = {"gateway": GW_IP, "gateway_mac": GW_MAC}
        self.engine.set_watch_scope(self.store.is_device_watched,
                                    lambda: network_equipment_ids(net_info, None))
        self.engine.set_class_model(True)
        self.engine.set_device_namer(self.store.get_device_display_name)
        self.router.set_class_delivery(True)

        # ui/scan_wiring.py: the LAN monitor built after a scan.
        self.monitor = am.AvailabilityMonitor(
            self.store,
            targets=[am.TargetConfig(host=ip, mac=mac, hostname=hn, label=hn)
                     for ip, mac, hn in ((NAS_IP, NAS_MAC, "nas-01"),
                                         (TV_IP, TV_MAC, "Living-room TV"),
                                         (GW_IP, GW_MAC, "router"))],
            threshold_provider=baselines.degraded_threshold,
            confirm_down=True,
        )
        self.rtt: dict = {NAS_IP: UP_RTT, TV_IP: UP_RTT, GW_IP: UP_RTT}
        monkeypatch.setattr(am, "_ping", lambda host: self.rtt[host])
        monkeypatch.setattr(am, "time", SimpleNamespace(time=lambda: self.now))
        self.start = self.now

    def mark(self, mac: str, on: bool = True) -> None:
        set_device_alert_opt_in(self.store, mac, on)

    def cycles(self, n: int, **rtt_by_ip: float) -> None:
        """n monitor cycles, 60 s apart; app.py's _on_cycle persists what fires."""
        self.rtt.update({_IP[k]: v for k, v in rtt_by_ip.items()})
        for _ in range(n):
            self.now += CYCLE_S
            result = self.monitor.run_cycle()
            fired = self.engine.evaluate_cycle({
                "ts": result.ts, "states": dict(result.states), "rtts": dict(result.rtts),
            })
            for a in fired:
                persist_alert(self.store, a)

    def alerts(self, ip: str) -> list:
        rows = self.store.get_alert_history(hours=24)
        return sorted((r for r in rows if r["host"] == ip), key=lambda r: r["ts"])

    def states(self, ip: str) -> list:
        rows = self.store.query_device_state_since(ip, self.start)
        return [r["state"] for i, r in enumerate(rows)
                if i == 0 or r["state"] != rows[i - 1]["state"]]

    def outage(self, minutes: int = 10, *names: str) -> None:
        """Up for 2 cycles, `names` off for `minutes`, back on for 3 cycles."""
        self.cycles(2)
        self.cycles(minutes, **{n: -1.0 for n in names})
        self.cycles(3, **{n: UP_RTT for n in names})


_IP = {"nas": NAS_IP, "tv": TV_IP, "gw": GW_IP}


@pytest.fixture
def rig(tmp_path, monkeypatch):
    return _Rig(tmp_path, monkeypatch)


def test_watched_device_off_ten_minutes_one_offline_one_back_online(rig):
    rig.mark(NAS_MAC)
    rig.outage(10, "nas", "tv")

    nas = rig.alerts(NAS_IP)
    assert [(r["rule_type"], r["severity"]) for r in nas] == [
        ("HOST_DOWN", "CRITICAL"), ("HOST_DOWN", "HEALTHY"),   # a recovery is HEALTHY (RULE-ALERT1)
    ], nas
    down, back = nas
    assert down["message"].startswith(f"Office NAS ({NAS_IP}) went offline")
    m = re.fullmatch(rf"Office NAS \({re.escape(NAS_IP)}\) is back online after (\d+) min\.",
                     back["message"])
    assert m and 8 <= int(m.group(1)) <= 11, back["message"]

    # One pop-up for "went offline", one for its recovery — nothing else.
    assert [(a.host, bool(getattr(a, "is_resolution", False))) for a in rig.toasts] == [
        (NAS_IP, False), (NAS_IP, True),
    ]


def test_unwatched_tv_off_no_alert_but_outage_recorded(rig):
    rig.mark(NAS_MAC)
    rig.outage(10, "nas", "tv")

    assert rig.alerts(TV_IP) == []
    assert all(a.host != TV_IP for a in rig.toasts)
    assert rig.states(TV_IP) == ["UP", "DOWN", "UP"]       # Availability History has it


def test_nothing_marked_nothing_fires(rig):
    rig.outage(10, "nas", "tv")

    assert rig.alerts(NAS_IP) == [] and rig.alerts(TV_IP) == []
    assert rig.toasts == []
    assert rig.states(NAS_IP) == ["UP", "DOWN", "UP"]


def test_unmarking_stops_the_next_outage_alerting(rig):
    rig.mark(NAS_MAC)
    rig.mark(NAS_MAC, on=False)
    rig.outage(10, "nas")

    assert rig.alerts(NAS_IP) == []
    assert rig.toasts == []


def test_router_alerts_without_being_marked(rig):
    """Decision D1 (kept): the gateway the routing table reports is equipment."""
    rig.outage(5, "gw")

    gw = rig.alerts(GW_IP)
    assert gw and gw[0]["rule_type"] == "HOST_DOWN" and gw[0]["severity"] == "CRITICAL"


def test_unwatched_device_slow_lossy_or_flapping_raises_nothing(tmp_path, monkeypatch):
    rig = _Rig(tmp_path, monkeypatch, all_device_rules_on=True)
    rig.cycles(2)
    for rtt in [400.0, -1.0, UP_RTT, -1.0, -1.0, UP_RTT, 400.0, -1.0, -1.0, UP_RTT] * 3:
        rig.cycles(1, tv=rtt)

    assert len(set(rig.states(TV_IP))) > 1                 # it really did misbehave
    assert rig.alerts(TV_IP) == []
    assert all(a.host != TV_IP for a in rig.toasts)


def test_marked_device_with_no_stored_address_still_alerts(tmp_path, monkeypatch):
    """Found live 2026-12-07: enrichment can write a known_device row before any
    scan records its IP. Marked from the Devices row (which passes the IP it
    shows), the device must still be found by the monitor's IP lookup."""
    rig = _Rig(tmp_path, monkeypatch)
    lone_mac = "aa:bb:cc:00:00:99"
    rig.store.upsert_known_device(lone_mac, device_type="Android Device",
                                  ts=rig.now - 600)                       # no IP
    rig.monitor.set_targets([am.TargetConfig(host="192.168.68.71", mac=lone_mac)])
    rig.rtt["192.168.68.71"] = UP_RTT
    _IP["phone"] = "192.168.68.71"
    set_device_alert_opt_in(rig.store, lone_mac, True, ip="192.168.68.71")
    rig.outage(10, "phone")

    phone = rig.alerts("192.168.68.71")
    assert [(r["rule_type"], r["severity"]) for r in phone] == [
        ("HOST_DOWN", "CRITICAL"), ("HOST_DOWN", "HEALTHY"),
    ]
