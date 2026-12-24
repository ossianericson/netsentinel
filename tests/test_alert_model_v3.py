"""
Alert model v3 — the app speaks only about devices the user chose, plus the
network itself (RULE-ALERT3, docs/internal/alert-model-audit-2026-12-07.md).

Measured on the reference network over 5.3 days: 119 problem alerts, 95 of them
Critical, ~18 pop-ups a day. 94 were presence alerts for a TV, a games console,
two tablets, a laptop and an unidentified device — none marked "Alert on this
device". The importance-tier inference let them through (stale MAC rows at the
same IP, a laptop recorded as "Router / Gateway").

Contract when the v3 model is wired (experimental/alert_model_v3, default ON):
  * a device-scoped rule fires only for a watched device or known network
    equipment (routing-table gateway, mesh nodes the mesh API reports) — the
    watch scope wins over the importance-tier gate;
  * Insight rules are never Critical and never interrupt;
  * pop-ups are decided per class; New Device (security) interrupts, Modem
    Signal Drop (network, Warning) does not.
"""
from __future__ import annotations

import time

import pytest

from modules.alert_engine import AlertEngine, AlertRule
from modules.alert_suppressor import (
    DEFAULT_ENABLED_RULES, _default_rules, reset_rule_switches_once,
    rule_settings_key,
)
from modules.alert_types import (
    AlertFired, DEVICE_SCOPED_RULE_TYPES, INSIGHT_RULE_TYPES,
    WATCH_SCOPED_RULE_TYPES,
)
from modules.device_importance import Tier
from modules.notification_router import NotificationRouter, ToastChannel

TV = "192.168.68.51"
WATCHED = "192.168.68.20"
GATEWAY = "192.168.68.1"


def _engine(*rules: AlertRule, watched=(WATCHED,), equipment=(GATEWAY,)) -> AlertEngine:
    eng = AlertEngine(store=None, rules=list(rules))
    eng.set_watch_scope(lambda host: host in set(watched), lambda: set(equipment))
    return eng


def _down(eng: AlertEngine, *hosts: str):
    return eng.evaluate_cycle({
        "ts": int(time.time()),
        "states": {h: "DOWN" for h in hosts},
        "rtts": {h: -1.0 for h in hosts},
    })


# ── Scope ─────────────────────────────────────────────────────────────────────

def test_unwatched_device_going_offline_raises_nothing():
    eng = _engine(
        AlertRule(name="Host Down", rule_type="HOST_DOWN"),
        AlertRule(name="Packet Loss", rule_type="LOSS_THRESHOLD"),
    )
    assert _down(eng, TV) == []


def test_unwatched_device_slow_raises_nothing():
    eng = _engine(AlertRule(name="High RTT", rule_type="RTT_THRESHOLD", threshold_ms=50))
    fired = eng.evaluate_cycle({"ts": int(time.time()), "states": {TV: "UP"},
                                "rtts": {TV: 400.0}})
    assert fired == []


def test_watched_device_going_offline_is_critical():
    eng = _engine(AlertRule(name="Host Down", rule_type="HOST_DOWN"))
    fired = _down(eng, WATCHED)
    assert [(a.rule_type, a.severity) for a in fired] == [("HOST_DOWN", "CRITICAL")]


def test_known_network_equipment_alerts_without_being_marked():
    eng = _engine(AlertRule(name="Host Down", rule_type="HOST_DOWN"))
    assert [a.host for a in _down(eng, GATEWAY)] == [GATEWAY]


def test_watch_scope_wins_over_an_inferred_critical_tier():
    """The laptop .74 was recorded as "Router / Gateway" → Tier.CRITICAL. An
    inferred tier must no longer decide who alerts."""
    eng = _engine(AlertRule(name="Host Down", rule_type="HOST_DOWN"))
    eng.set_device_tier_provider(lambda host: Tier.CRITICAL)
    assert _down(eng, "192.168.68.74") == []


def test_equipment_set_is_read_live_not_snapshotted():
    """Mesh nodes arrive after startup (first mesh poll) — the provider is a
    callable so a node reported later is covered without rewiring."""
    nodes: set = set()
    eng = AlertEngine(store=None, rules=[AlertRule(name="Host Down", rule_type="HOST_DOWN")])
    eng.set_watch_scope(lambda host: False, lambda: nodes)
    assert _down(eng, "192.168.68.64") == []
    nodes.add("192.168.68.64")
    eng2 = AlertEngine(store=None, rules=[AlertRule(name="Host Down", rule_type="HOST_DOWN")])
    eng2.set_watch_scope(lambda host: False, lambda: nodes)
    assert len(_down(eng2, "192.168.68.64")) == 1


def test_device_gone_is_watch_scoped():
    assert "DEVICE_GONE" in WATCH_SCOPED_RULE_TYPES
    assert DEVICE_SCOPED_RULE_TYPES <= WATCH_SCOPED_RULE_TYPES
    eng = _engine(AlertRule(name="Device Gone", rule_type="DEVICE_GONE"))
    assert eng._out_of_scope("ae:8b:b4:0d:7e:7d", "DEVICE_GONE")
    assert not eng._out_of_scope(WATCHED, "DEVICE_GONE")


def test_network_and_security_rules_are_never_watch_gated():
    eng = _engine()
    for rt in ("NEW_DEVICE", "ARP_SPOOF", "ROGUE_DHCP", "MESH_DEGRADED",
               "INFRA_UNREACHABLE", "SERVICE_DOWN", "CERT_EXPIRY"):
        assert not eng._out_of_scope(TV, rt), rt


def test_a_failing_watch_lookup_does_not_silence_a_real_alert():
    eng = AlertEngine(store=None, rules=[AlertRule(name="Host Down", rule_type="HOST_DOWN")])

    def _boom(host):
        raise RuntimeError("db locked")

    eng.set_watch_scope(_boom, set)
    assert len(_down(eng, WATCHED)) == 1


def test_without_watch_scope_legacy_behaviour_is_unchanged():
    eng = AlertEngine(store=None, rules=[AlertRule(name="Host Down", rule_type="HOST_DOWN")])
    assert len(_down(eng, TV)) == 1


# ── Class severity ────────────────────────────────────────────────────────────

def test_insight_rules_are_never_critical_under_the_class_model():
    eng = _engine(AlertRule(name="Trend Forecast", rule_type="TREND_FORECAST"))
    eng.set_class_model(True)
    alert = eng._fire_if_cooled(eng.get_rules()[0], f"{WATCHED}::rtt_ms", int(time.time()),
                                message="m", severity="CRITICAL", value=None,
                                scope_host=WATCHED)
    assert alert is not None and alert.severity == "WARNING"


def test_packet_loss_is_a_warning_and_leaves_full_outages_to_host_down():
    eng = _engine(
        AlertRule(name="Host Down", rule_type="HOST_DOWN"),
        AlertRule(name="Packet Loss", rule_type="LOSS_THRESHOLD"),
    )
    eng.set_class_model(True)
    fired = _down(eng, WATCHED)
    assert [(a.rule_type, a.severity) for a in fired] == [("HOST_DOWN", "CRITICAL")]
    # Not DOWN yet but no reply this cycle — loss on its own is a Warning.
    eng2 = _engine(AlertRule(name="Packet Loss", rule_type="LOSS_THRESHOLD"))
    eng2.set_class_model(True)
    fired2 = eng2.evaluate_cycle({"ts": int(time.time()), "states": {WATCHED: "UP"},
                                  "rtts": {WATCHED: -1.0}})
    assert [a.severity for a in fired2] == ["WARNING"]


# ── Delivery by class ─────────────────────────────────────────────────────────

def _alert(rule_type, severity="WARNING"):
    return AlertFired(rule_name=rule_type.title(), rule_type=rule_type, host="h",
                      message="m", severity=severity, ts=1)


def _router(class_delivery=True):
    r = NotificationRouter()
    r.set_channels([ToastChannel(enabled=True, min_severity="WARNING")])
    shown: list = []
    r.set_toast_callback(shown.append)
    r.set_class_delivery(class_delivery)
    return r, shown


@pytest.mark.parametrize("rt", sorted(INSIGHT_RULE_TYPES))
def test_insight_never_interrupts_even_at_critical(rt):
    r, shown = _router()
    r.dispatch(_alert(rt, "CRITICAL"))
    assert shown == []


def test_new_device_interrupts_under_the_class_model():
    r, shown = _router()
    r.dispatch(_alert("NEW_DEVICE"))
    assert len(shown) == 1


def test_modem_signal_warning_does_not_interrupt():
    r, shown = _router()
    r.dispatch(_alert("MODEM_SIGNAL_DROP"))
    assert shown == []


def test_watched_device_offline_interrupts():
    r, shown = _router()
    r.dispatch(_alert("HOST_DOWN", "CRITICAL"))
    assert len(shown) == 1


def test_legacy_delivery_unchanged_when_class_model_off():
    r, shown = _router(class_delivery=False)
    r.dispatch(_alert("TREND_FORECAST", "CRITICAL"))
    r.dispatch(_alert("NEW_DEVICE"))
    assert [a.rule_type for a in shown] == ["TREND_FORECAST"]


# ── Defaults and the one-time reset (D3) ──────────────────────────────────────

def test_default_rule_set_matches_the_audit_table():
    assert DEFAULT_ENABLED_RULES == frozenset({
        "Internet Down", "Host Down", "Host Flapping", "New Device", "Cert Expiring",
        "Infrastructure Unreachable", "Mesh Degraded", "Modem Signal Drop",
        "DNS Latency", "ARP Spoof Detected", "Rogue DHCP Server",
        "New Internet Exposure", "New CVE Found",
    })
    names = {r.name for r in _default_rules()}
    assert DEFAULT_ENABLED_RULES <= names


def test_no_insight_rule_is_on_by_default():
    for r in _default_rules():
        if r.rule_type in INSIGHT_RULE_TYPES:
            assert r.name not in DEFAULT_ENABLED_RULES, r.name


def test_saved_switches_are_reset_once():
    store = {rule_settings_key("Host Down"): False,
             rule_settings_key("Trend Forecast"): True,
             "alerts/sensitivity": "balanced"}

    def _remove(k):
        store.pop(k, None)

    assert reset_rule_switches_once(store.get, store.__setitem__, _remove) is True
    assert rule_settings_key("Host Down") not in store
    assert rule_settings_key("Trend Forecast") not in store
    assert store["alerts/sensitivity"] == "balanced"   # other settings untouched
    # Second launch: the user's new choice is kept.
    store[rule_settings_key("Host Down")] = False
    assert reset_rule_switches_once(store.get, store.__setitem__, _remove) is False
    assert store[rule_settings_key("Host Down")] is False


# ── Known network equipment (D1) ──────────────────────────────────────────────

def test_equipment_is_the_routing_gateway_and_reported_mesh_nodes_only():
    from types import SimpleNamespace
    from modules.alert_suppressor import network_equipment_ids

    net_info = {"gateway": GATEWAY, "gateway_mac": "3c:64:cf:e0:27:02"}
    units = [SimpleNamespace(ip="192.168.68.64", mac="aa:bb:cc:00:00:01"),
             SimpleNamespace(ip="", mac="")]
    assert network_equipment_ids(net_info, units) == {
        GATEWAY, "3c:64:cf:e0:27:02", "192.168.68.64", "aa:bb:cc:00:00:01"}


def test_equipment_tolerates_an_unresolved_gateway_and_no_mesh():
    from modules.alert_suppressor import network_equipment_ids

    # RULE-NET1 — gateway/gateway_mac are None until they resolve.
    assert network_equipment_ids({"gateway": None, "gateway_mac": None}, None) == set()
    assert network_equipment_ids(None, []) == set()


# ── app.py wiring (RULE-DBG5: the preferred path must actually be selected) ───

def test_app_wires_the_v3_model_in_the_right_order():
    from pathlib import Path

    src = (Path(__file__).resolve().parent.parent / "app.py").read_text(encoding="utf-8")
    flag = src.index('"experimental/alert_model_v3", True')
    reset = src.index("_reset_switches(_rule_qs.value")
    rules_read = src.index("_rules = alerts.get_rules()")
    window = src.index("window = Dashboard(")
    scope = src.index("alerts.set_watch_scope(")
    assert flag < reset < rules_read, "reset must run before the rules read their switches"
    assert window < scope, "equipment provider reads window._net_info / _mesh_units"
    assert "store.is_device_watched" in src[scope:scope + 200]
    v3_block = src[src.index("if _alert_model_v3:", window):scope + 800]
    assert "alerts.set_device_namer(store.get_device_display_name)" in v3_block, (
        "Step 2 wording: device alerts are named only when app.py wires the namer"
    )
    assert "alerts.set_class_model(True)" in src
    assert "notif_router.set_class_delivery(True)" in src
