"""Tests for modules/alert_engine_checks4.py — _AlertChecksMixin4
(V6 Sprint 4 — ARP_SPOOF / ROGUE_DHCP / CONFIG_DRIFT)."""
from __future__ import annotations

from modules.alert_engine import AlertEngine, AlertRule
from modules.arp_monitor import SpoofEvent
from modules.arp_watch import ArpWatchReport
from modules.config_baseline import build_snapshot_from_scan, diff_snapshots
from modules.dhcp_detector import DHCPOffer
from modules.dhcp_watch import DhcpWatchReport


def test_import_mixin():
    from modules.alert_engine_checks4 import _AlertChecksMixin4
    assert _AlertChecksMixin4 is not None


def test_mixin_methods_present():
    from modules.alert_engine_checks4 import _AlertChecksMixin4
    assert hasattr(_AlertChecksMixin4, "evaluate_arp_watch_checks")
    assert hasattr(_AlertChecksMixin4, "evaluate_dhcp_watch_checks")
    assert hasattr(_AlertChecksMixin4, "evaluate_config_drift_checks")


def test_evaluate_arp_watch_checks_no_events():
    engine = AlertEngine(rules=[AlertRule(name="arp", rule_type="ARP_SPOOF", cooldown_s=0)])
    fired = engine.evaluate_arp_watch_checks(ArpWatchReport(events=[]))
    assert fired == []


def test_evaluate_arp_watch_checks_gateway_hijack_is_critical():
    engine = AlertEngine(rules=[AlertRule(name="arp", rule_type="ARP_SPOOF", cooldown_s=0)])
    evt = SpoofEvent(
        event_type="GATEWAY_HIJACK", attacker_mac="11:22:33:44:55:66",
        attacker_ip="192.168.1.50", victim_ip="192.168.1.1",
        original_mac="aa:bb:cc:dd:ee:ff", verdict="GATEWAY HIJACK: ...",
    )
    fired = engine.evaluate_arp_watch_checks(ArpWatchReport(events=[evt]))
    assert len(fired) == 1
    assert fired[0].rule_type == "ARP_SPOOF"
    assert fired[0].severity == "CRITICAL"
    assert fired[0].host == "192.168.1.1"


def test_evaluate_dhcp_watch_checks_ignores_legitimate_offers():
    engine = AlertEngine(rules=[AlertRule(name="dhcp", rule_type="ROGUE_DHCP", cooldown_s=0)])
    legit = DHCPOffer(server_ip="192.168.1.1", server_mac="aa:bb:cc:dd:ee:ff",
                       offered_ip="192.168.1.100", gateway="192.168.1.1", is_rogue=False)
    fired = engine.evaluate_dhcp_watch_checks(DhcpWatchReport(offers=[legit], rogue_offers=[]))
    assert fired == []


def test_evaluate_dhcp_watch_checks_fires_for_rogue_offer():
    engine = AlertEngine(rules=[AlertRule(name="dhcp", rule_type="ROGUE_DHCP", cooldown_s=0)])
    rogue = DHCPOffer(server_ip="192.168.1.99", server_mac="11:22:33:44:55:66",
                       offered_ip="192.168.1.101", gateway="192.168.1.99", is_rogue=True,
                       verdict="ROGUE DHCP SERVER: ...")
    fired = engine.evaluate_dhcp_watch_checks(DhcpWatchReport(offers=[rogue], rogue_offers=[rogue]))
    assert len(fired) == 1
    assert fired[0].rule_type == "ROGUE_DHCP"
    assert fired[0].severity == "CRITICAL"
    assert fired[0].host == "192.168.1.99"


def test_evaluate_config_drift_checks_no_drift():
    engine = AlertEngine(rules=[AlertRule(name="drift", rule_type="CONFIG_DRIFT", cooldown_s=0)])
    old = build_snapshot_from_scan([{"ip": "192.168.1.10", "device_type": "router"}])
    old.id = 1
    new = build_snapshot_from_scan([{"ip": "192.168.1.10", "device_type": "router"}])
    new.id = 2
    diff = diff_snapshots(old, new)
    fired = engine.evaluate_config_drift_checks(diff)
    assert fired == []


def test_evaluate_config_drift_checks_added_removed_and_role_change():
    engine = AlertEngine(rules=[AlertRule(name="drift", rule_type="CONFIG_DRIFT", cooldown_s=0)])
    old = build_snapshot_from_scan([
        {"ip": "192.168.1.10", "device_type": "router"},
        {"ip": "192.168.1.20", "device_type": "iot"},
    ])
    old.id = 1
    new = build_snapshot_from_scan([
        {"ip": "192.168.1.10", "device_type": "server"},   # role changed
        {"ip": "192.168.1.30", "device_type": "iot"},       # added
    ])
    new.id = 2
    diff = diff_snapshots(old, new)

    fired = engine.evaluate_config_drift_checks(diff)
    hosts = {a.host for a in fired}
    assert hosts == {"192.168.1.10", "192.168.1.20", "192.168.1.30"}
    assert all(a.rule_type == "CONFIG_DRIFT" for a in fired)


# ── ARP identity triage (harmless owner changes vs MITM) ─────────────────────

from modules.arp_identity_triage import DeviceFacts, TriageContext  # noqa: E402

_NOW = 1_765_468_179
_TAB, _SAMSUNG, _IP = "ce:61:8e:b7:91:5b", "64:e7:d8:6f:81:de", "192.168.68.63"
_PRIVACY = "2a:11:22:33:44:55"


def _triage_ctx(marks=()):
    facts = {
        _TAB: DeviceFacts(known=True, last_seen=_NOW - 6 * 86400, name="Galaxy-Tab-A8", ip_count=11),
        _SAMSUNG: DeviceFacts(known=True, last_seen=_NOW - 6 * 86400, name="Samsung",
                              vendor="Samsung", ip_count=11),
    }
    return TriageContext(device_facts=facts.get, ip_mac_count=lambda ip: 11 if ip == _IP else 0,
                         known_changes=frozenset(marks), now=lambda: _NOW)


def _both_rules_engine(marks=()):
    engine = AlertEngine(rules=[
        AlertRule(name="arp", rule_type="ARP_SPOOF", cooldown_s=0),
        AlertRule(name="arp identity", rule_type="ARP_IDENTITY_CHANGE", cooldown_s=0),
    ])
    engine.set_arp_identity_context(lambda: _triage_ctx(marks))
    return engine


def _takeover_evt(new=_TAB, ip=_IP, **kw):
    return SpoofEvent(event_type="IP_TAKEOVER", attacker_mac=new, attacker_ip=ip, victim_ip=ip,
                      original_mac=_SAMSUNG, verdict="ARP SPOOF: ... Classic MITM attack pattern.", **kw)


def test_dhcp_reassignment_raises_no_alert_but_is_assessed():
    engine = _both_rules_engine()
    evt = _takeover_evt()
    assert engine.evaluate_arp_watch_checks(ArpWatchReport(events=[evt])) == []
    assert evt.assessment.classification == "ADDRESS_REASSIGNED"


def test_identity_change_is_an_info_insight_alert_that_never_interrupts():
    import json
    from modules.notification_router import _interrupts

    engine = _both_rules_engine()
    # Owner gone for days, privacy MAC never seen before, address not a churn pool.
    evt = _takeover_evt(new=_PRIVACY, ip="192.168.68.40")
    fired = engine.evaluate_arp_watch_checks(ArpWatchReport(events=[evt]))
    assert [a.rule_type for a in fired] == ["ARP_IDENTITY_CHANGE"]
    alert = fired[0]
    assert alert.severity == "INFO"
    assert "not an attack" in alert.message
    assert alert.confidence == evt.assessment.confidence
    assert "laa_new_mac" in json.loads(alert.evidence_json)["reasons"]
    assert not _interrupts(alert)
    assert not _interrupts(alert, by_class=True)


def test_marked_pair_raises_nothing():
    engine = _both_rules_engine(marks={("192.168.68.40", _PRIVACY)})
    evt = _takeover_evt(new=_PRIVACY, ip="192.168.68.40")
    assert engine.evaluate_arp_watch_checks(ArpWatchReport(events=[evt])) == []
    assert evt.assessment.suppressed


def test_dual_claim_is_a_critical_arp_spoof_even_for_a_marked_pair():
    engine = _both_rules_engine(marks={(_IP, _TAB)})
    evt = _takeover_evt(concurrent_claim=True)
    evt.event_type = "DUAL_CLAIM"
    fired = engine.evaluate_arp_watch_checks(ArpWatchReport(events=[evt]))
    assert [(a.rule_type, a.severity) for a in fired] == [("ARP_SPOOF", "CRITICAL")]


def test_gateway_hijack_stays_critical_with_triage_on():
    engine = _both_rules_engine()
    evt = _takeover_evt()
    evt.event_type = "GATEWAY_HIJACK"
    fired = engine.evaluate_arp_watch_checks(ArpWatchReport(events=[evt]))
    assert [(a.rule_type, a.severity) for a in fired] == [("ARP_SPOOF", "CRITICAL")]


def test_without_history_a_takeover_alerts_exactly_as_before():
    engine = AlertEngine(rules=[AlertRule(name="arp", rule_type="ARP_SPOOF", cooldown_s=0)])
    evt = _takeover_evt()
    fired = engine.evaluate_arp_watch_checks(ArpWatchReport(events=[evt]))
    assert [(a.rule_type, a.severity) for a in fired] == [("ARP_SPOOF", "WARNING")]
    assert fired[0].message.startswith("ARP SPOOF:")


def test_events_are_assessed_even_when_no_rule_is_enabled():
    engine = AlertEngine(rules=[])
    engine.set_arp_identity_context(lambda: _triage_ctx())
    evt = _takeover_evt()
    engine.evaluate_arp_watch_checks(ArpWatchReport(events=[evt]))
    assert evt.assessment.severity == "INFO"


def test_identity_change_rule_is_an_insight_and_off_by_default():
    from modules.alert_suppressor import _default_rules, default_enabled
    from modules.alert_types import INSIGHT_RULE_TYPES, RULE_TYPES

    assert "ARP_IDENTITY_CHANGE" in RULE_TYPES
    assert "ARP_IDENTITY_CHANGE" in INSIGHT_RULE_TYPES
    rule = next(r for r in _default_rules() if r.rule_type == "ARP_IDENTITY_CHANGE")
    assert not default_enabled(rule.name)
