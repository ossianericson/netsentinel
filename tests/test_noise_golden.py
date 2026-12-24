"""Alert noise on a normal home network (trust work, session B1).

Known situation -> known number of alerts, with the engine set up the way app.py sets
it up for a new user. The rule: users get real issues, not noise, and no real issue goes
quiet because of it.
"""
from __future__ import annotations

import time
from types import SimpleNamespace as NS

import pytest

from modules.alert_engine import AlertEngine
from modules.alert_suppressor import default_enabled
from modules.alert_types import INCIDENT_RULE_TYPES, REPEATING_FINDING_RULE_TYPES

GW = "192.168.1.1"
U, D, G = "UP", "DOWN", "DEGRADED"
T0 = 1_800_000_000


def _engine(watched=(), answered=lambda host: True, lan=lambda hosts: True) -> AlertEngine:
    e = AlertEngine()
    rules = e.get_rules()
    for r in rules:
        r.enabled = default_enabled(r.name)
    e.set_rules(rules)
    e.set_watch_scope(lambda h: h in watched, lambda: {GW})
    e.set_class_model(True)
    e.set_outage_confirmation(2)
    e.set_answer_history(answered)
    e.set_lan_check(lan)
    return e


def _play(e, cycles, start=0):
    """cycles: one dict host->state per minute. Returns [(minute, alert)]."""
    out = []
    for i, states in enumerate(cycles, start):
        rtts = {h: (-1.0 if s == D else 200.0 if s == G else 5.0) for h, s in states.items()}
        out += [(i, a) for a in e.evaluate_cycle({"ts": T0 + 60 * i, "states": states, "rtts": rtts})]
    return out


def _gw(pattern):
    return [{GW: s} for s in pattern]


def _brief(played):
    return [(i, a.rule_type, a.is_resolution) for i, a in played]


# ── One device ────────────────────────────────────────────────────────────────

def test_one_lost_ping_is_not_an_outage():
    assert _play(_engine(), _gw([U, U, D, U, U, U, D, U])) == []


def test_two_failed_checks_are_an_outage_with_one_recovery():
    played = _play(_engine(), _gw([U, D, D, D, D, U, U]))
    assert _brief(played) == [(2, "HOST_DOWN", False), (5, "HOST_DOWN", True)]


def test_a_slow_device_is_not_going_online_and_offline():
    assert _play(_engine(), _gw([U, G] * 10)) == []


def test_a_router_that_never_answers_ping_did_not_go_offline():
    assert _play(_engine(answered=lambda h: False), _gw([D] * 5)) == []


def test_a_router_that_answered_last_week_and_is_silent_now_is_reported():
    assert _brief(_play(_engine(), _gw([D] * 5))) == [(1, "HOST_DOWN", False)]


def test_an_unreadable_history_never_hides_an_outage():
    def boom(host):
        raise RuntimeError("database is locked")
    assert _brief(_play(_engine(answered=boom), _gw([D] * 3))) == [(1, "HOST_DOWN", False)]


def test_real_flapping_is_one_alert_and_one_all_clear():
    played = _play(_engine(), _gw([U, U, D, D] * 10 + [U] * 15))
    flaps = [(i, a.is_resolution) for i, a in played if a.rule_type == "FLAP"]
    assert [r for _i, r in flaps] == [False, True], _brief(played)
    assert flaps[1][0] >= 40


def test_losing_every_other_ping_is_still_reported():
    """Never two in a row, so no outage, but half of everything is lost."""
    assert "FLAP" in [a.rule_type for _i, a in _play(_engine(), _gw([U, D] * 10))]


def test_flapping_is_an_incident():
    assert "FLAP" in INCIDENT_RULE_TYPES


# ── Several devices ───────────────────────────────────────────────────────────

SIX = [f"192.168.1.{i}" for i in range(10, 16)]


def test_six_devices_out_and_back_is_one_alert_and_one_recovery():
    others = {"192.168.1.50": U}
    down, up = {h: D for h in SIX} | others, {h: U for h in SIX} | others
    played = _play(_engine(SIX), [up, down, down, down, up, up])
    assert [(i, a.host, a.is_resolution) for i, a in played] == [
        (2, "(network)", False), (4, "(network)", True)]
    assert "internet" not in played[0][1].message      # nothing here says so
    assert "answering again after 2 min" in played[1][1].message


def test_what_stays_off_after_a_group_outage_is_named_and_closed_later():
    others = {"192.168.1.50": U}
    down, up = {h: D for h in SIX} | others, {h: U for h in SIX} | others
    partly = up | {SIX[0]: D}
    played = _play(_engine(SIX), [up, down, down, partly, partly, up])
    assert [(i, a.host, a.is_resolution) for i, a in played] == [
        (2, "(network)", False), (3, "(network)", True), (5, SIX[0], True)]
    assert f"Still offline: {SIX[0]}" in played[1][1].message


def test_router_and_one_device_down_together_is_one_alert():
    played = _play(_engine(["192.168.1.20"]),
                   [{GW: U, "192.168.1.20": U}] + [{GW: D, "192.168.1.20": D}] * 3)
    assert [(i, a.host) for i, a in played] == [(2, "(network)")]
    assert "Nothing on your network answers this PC" in played[0][1].message


def test_internet_targets_down_name_the_internet():
    hosts = ["8.8.8.8", "1.1.1.1"]
    played = _play(_engine(hosts), [{h: U for h in hosts}] + [{h: D for h in hosts}] * 2)
    assert "your internet connection may be down" in played[0][1].message


def test_a_group_outage_is_closed_after_a_restart():
    e = _engine(SIX)
    e.load_open_incidents([{"dedup_key": "Host Down::(network)", "rule_type": "HOST_DOWN", "ts": T0 - 600}])
    assert _play(e, [{"8.8.8.8": U, "1.1.1.1": U}]) == []      # says nothing about the home network
    played = _play(e, [{h: U for h in SIX}], start=1)
    assert [(a.host, a.is_resolution) for _i, a in played] == [("(network)", True)]


def test_this_pc_without_its_network_is_not_an_outage_of_the_devices():
    e = _engine(SIX, lan=lambda hosts: False)
    assert _play(e, [{h: U for h in SIX}] + [{h: D for h in SIX}] * 5) == []


# ── Is this PC on their network? ──────────────────────────────────────────────

def _addr(ip, mask):
    import socket
    return NS(family=socket.AF_INET, address=ip, netmask=mask)


@pytest.mark.parametrize("addrs, up, hosts, expected", [
    ({"Wi-Fi": [_addr("192.168.1.7", "255.255.255.0")]}, True, [GW], True),
    ({"Wi-Fi": [_addr("10.20.0.7", "255.255.0.0")]}, True, [GW, SIX[0]], False),    # laptop at work
    ({"Wi-Fi": [_addr("169.254.3.4", "255.255.0.0")]}, True, [GW], False),          # no address
    ({"Wi-Fi": [_addr("192.168.1.7", "255.255.255.0")]}, False, [GW], False),       # Wi-Fi off
    ({"Wi-Fi": [_addr("10.20.0.7", "255.255.0.0")]}, True, ["8.8.8.8"], True),
    ({"Wi-Fi": [_addr("10.20.0.7", "255.255.0.0")]}, True, ["nas.local"], True),    # unknown: fail open
])
def test_on_same_network_as(addrs, up, hosts, expected):
    from modules.utils_net import on_same_network_as
    assert on_same_network_as(hosts, addrs, {"Wi-Fi": NS(isup=up)}) is expected


def test_the_store_knows_whether_a_host_ever_answered(tmp_path):
    from modules.metric_store import MetricStore
    store = MetricStore(db_path=tmp_path / "n.db")
    now = int(time.time())
    for ip, state in ((GW, "DOWN"), ("192.168.1.2", "UP"), ("192.168.1.3", "DEGRADED")):
        store.record_device_state(ip=ip, mac=None, hostname=None, state=state, ts=now - 100)
    assert [store.host_answered_since(f"192.168.1.{i}", now - 200) for i in (1, 2, 3)] == [False, True, True]
    assert store.host_answered_since("192.168.1.2", now - 50) is False


# ── Mesh ──────────────────────────────────────────────────────────────────────

def _mesh(e, polls):
    out = []
    for i, kw in enumerate(polls):
        out += [(i, a.is_resolution) for a in e.evaluate_mesh_checks(**({"unit_count": 3} | kw))]
    return out


def test_a_mesh_point_that_restarts_is_not_a_fault():
    ok, off = {"online_count": 3}, {"online_count": 2}
    assert _mesh(_engine(), [ok, off, off, ok, off, ok]) == []
    assert _mesh(_engine(), [ok, off, off, off, off, ok]) == [(3, False), (5, True)]


def test_a_weak_mesh_point_at_the_limit_is_reported_once():
    polls = [{"online_count": 3, "worst_unit": "Attic", "worst_rssi": r}
             for r in (-76, -77, -76, -74, -76, -74, -73, -76, -74)]
    assert _mesh(_engine(), polls) == [(2, False)]


def test_one_dead_mesh_point_is_one_alert_whoever_sees_it_first():
    node = "192.168.1.2"
    off = {"online_count": 2, "offline": [("Attic", node)]}
    # The ping check first, then the mesh.
    e = _engine([node])
    assert len(_play(e, [{node: U, GW: U}] + [{node: D, GW: U}] * 2)) == 1
    assert _mesh(e, [off] * 5) == []
    # The mesh first, then the ping check.
    e = _engine([node])
    assert len(_mesh(e, [off] * 4)) == 1
    assert _play(e, [{node: U, GW: U}] + [{node: D, GW: U}] * 4) == []


def test_the_mesh_alert_names_the_point():
    e = _engine()
    for _ in range(3):
        fired = e.evaluate_mesh_checks(3, 2, offline=[("Attic", "192.168.1.2")])
    assert "1 of 3 mesh node(s) offline: Attic" in fired[0].message


# ── The same finding on every background check ─────────────────────────────────

def _dhcp(e, monkeypatch, at, mac="aa:aa:aa:00:00:09"):
    import modules.alert_engine_checks4 as c4
    monkeypatch.setattr(c4, "time", NS(time=lambda: at))
    offer = NS(server_ip="192.168.1.9", server_mac=mac, verdict="ROGUE DHCP SERVER")
    return len(e.evaluate_dhcp_watch_checks(NS(rogue_offers=[offer])))


def test_a_rogue_dhcp_server_is_reported_once_then_daily(monkeypatch):
    e = _engine()
    counts = [_dhcp(e, monkeypatch, T0 + 1800 * i) for i in range(50)]     # 25 hours
    assert counts[0] == 1 and sum(counts) == 2 and counts[48] == 1


def test_acknowledging_mutes_that_finding_and_no_other(monkeypatch):
    e = _engine()
    assert _dhcp(e, monkeypatch, T0) == 1
    e.load_ack_holds([{"rule_name": "Rogue DHCP Server", "host": "192.168.1.9",
                       "acked_ts": T0 + 3600 * 20}])
    assert _dhcp(e, monkeypatch, T0 + 3600 * 25) == 0        # the daily reminder, muted
    assert _dhcp(e, monkeypatch, T0 + 3600 * 25, mac="bb:bb:bb:00:00:09") == 1   # another server


def test_repeating_findings_are_the_ones_background_checks_repeat():
    assert REPEATING_FINDING_RULE_TYPES == {"ARP_SPOOF", "ROGUE_DHCP", "CERT_EXPIRED"}


# ── Scheduled checks and restarts ─────────────────────────────────────────────

@pytest.mark.parametrize("last_run_ago, expected", [
    (3600, 23 * 3600),          # ran an hour ago: 23 h to go
    (25 * 3600, 0),             # overdue
    (None, 0),                  # never ran
    (-3600, 0),                 # clock was changed: proves nothing
])
def test_a_daily_check_waits_for_its_turn_after_a_restart(last_run_ago, expected):
    from workers.proactive_probe_worker import ProactiveProbeWorker
    w = ProactiveProbeWorker(probe=lambda: None, interval_s=24 * 3600)
    last = 0.0 if last_run_ago is None else time.time() - last_run_ago
    w.set_run_memory(lambda: last, lambda ts: None)
    assert abs(w._first_wait_s() - expected) <= 2


def test_a_finished_check_is_remembered_and_a_failed_one_is_not():
    from workers.proactive_probe_worker import ProactiveProbeWorker
    for probe, runs in ((lambda: 1, 1), (lambda: 1 / 0, 0)):
        saved = []
        w = ProactiveProbeWorker(probe=probe, interval_s=60)
        w.set_run_memory(lambda: 0.0, saved.append)
        w._wait = lambda s, w=w: setattr(w, "_running", w._running and s == 0)   # one round
        w.run()
        assert len(saved) == runs
        w.deleteLater()


def test_a_nameless_phone_with_a_new_private_address_is_not_called_a_stranger():
    def message(mac, hostname=""):
        dev = NS(mac=mac, ip="192.168.1.30", hostname=hostname, vendor="")
        fired = _engine().evaluate_tracker_result(NS(new_devices=[dev], gone_devices=[], is_baseline=False))
        return fired[0].message
    assert "one you already own" in message("da:a1:19:00:00:01")
    assert "was this expected?" in message("00:1b:63:00:00:01")
    assert "was this expected?" in message("da:a1:19:00:00:01", "Visitor-phone")
