"""Tests for modules/arp_identity_triage.py — tells a harmless ARP owner change
(DHCP reassignment, privacy-MAC re-registration) from a real MITM.

The reference case is a real event from the owner's network (2026-12-11):
the Galaxy Tab A8 (privacy MAC ce:61:8e:b7:91:5b) was handed 192.168.68.63
by DHCP while this PC's ARP cache still held a separate Samsung device
(64:e7:d8:6f:81:de) for that address. ARP Spoof Watch called it a
"Classic MITM attack pattern".
"""
from __future__ import annotations

from modules.arp_identity_triage import (
    DeviceFacts,
    TriageContext,
    assess,
)
from modules.arp_monitor import SpoofEvent

NOW = 1_765_468_179          # 2026-12-11 16:29 local
DAY = 86_400

TAB = "ce:61:8e:b7:91:5b"     # Galaxy-Tab-A8, locally administered (privacy) MAC
SAMSUNG = "64:e7:d8:6f:81:de"  # separate Samsung device, real Samsung OUI
IP = "192.168.68.63"


def _ctx(facts=None, ip_macs=None, marks=(), vendors=None):
    facts = facts if facts is not None else {
        TAB: DeviceFacts(known=True, last_seen=NOW - 6 * DAY, name="Galaxy-Tab-A8",
                         vendor="Unknown", ip_count=11),
        SAMSUNG: DeviceFacts(known=True, last_seen=NOW - 6 * DAY, name="Samsung",
                             vendor="Samsung", ip_count=11),
    }
    ip_macs = ip_macs if ip_macs is not None else {IP: 11}
    vendors = vendors if vendors is not None else {SAMSUNG: "Samsung Electronics Co.,Ltd"}
    return TriageContext(
        device_facts=facts.get,
        ip_mac_count=lambda ip: ip_macs.get(ip, 0),
        known_changes=frozenset(marks),
        vendor_of=vendors.get,
        now=lambda: NOW,
    )


def _takeover(new=TAB, old=SAMSUNG, ip=IP, **kw):
    return SpoofEvent(
        event_type="IP_TAKEOVER", attacker_mac=new, attacker_ip=ip, victim_ip=ip,
        original_mac=old, verdict="ARP SPOOF: ...", **kw,
    )


def test_real_dhcp_reassignment_between_two_known_devices_is_info():
    a = assess(_takeover(), _ctx())
    assert a.classification == "ADDRESS_REASSIGNED"
    assert a.severity == "INFO"
    assert not a.suppressed
    for code in ("laa_new_mac", "new_mac_known", "owner_known", "ip_churn_pool"):
        assert code in a.reasons, a.reasons


# ── Vetoes: a classic MITM signature is never softened ───────────────────────

def _assert_mitm(a, veto):
    assert a.classification == "MITM_SUSPECTED", a
    assert a.severity == "CRITICAL"
    assert veto in a.reasons, a.reasons
    assert not a.suppressed


def test_gateway_hijack_is_never_downgraded_even_with_benign_history():
    evt = _takeover()
    evt.event_type = "GATEWAY_HIJACK"
    _assert_mitm(assess(evt, _ctx()), "VETO_gateway")


def test_dual_claim_is_critical():
    evt = _takeover()
    evt.event_type = "DUAL_CLAIM"
    _assert_mitm(assess(evt, _ctx()), "VETO_concurrent")


def test_takeover_with_old_owner_still_answering_is_critical():
    _assert_mitm(assess(_takeover(concurrent_claim=True), _ctx()), "VETO_concurrent")


def test_new_mac_keeping_its_own_address_is_critical():
    # A spoofer keeps its own IP and claims the victim's as well; a device that
    # DHCP moved gives its old address up.
    evt = _takeover(attacker_other_ips=["192.168.68.59"])
    _assert_mitm(assess(evt, _ctx()), "VETO_multi_ip")


def test_rapid_owner_flips_are_critical():
    _assert_mitm(assess(_takeover(flip_count=3), _ctx()), "VETO_flipflop")


def test_user_mark_never_silences_a_veto():
    evt = _takeover(concurrent_claim=True)
    a = assess(evt, _ctx(marks={(IP, TAB)}))
    _assert_mitm(a, "VETO_concurrent")


def test_vetoes_apply_without_any_history():
    evt = _takeover()
    evt.event_type = "GATEWAY_HIJACK"
    _assert_mitm(assess(evt, None), "VETO_gateway")


# ── Same device, new MAC (the spec's Samsung TV case) ────────────────────────

NEW_PRIVACY = "2a:11:22:33:44:55"   # never seen before, locally administered
NEW_SAMSUNG = "8c:79:f5:00:00:01"   # never seen before, real OUI


def _owner_only(last_seen_age_s, vendor="Samsung"):
    return {SAMSUNG: DeviceFacts(known=True, last_seen=NOW - last_seen_age_s,
                                 name="Living-room TV", vendor=vendor, ip_count=1)}


def test_privacy_mac_replacing_a_device_gone_for_days_is_identity_change():
    a = assess(_takeover(new=NEW_PRIVACY), _ctx(facts=_owner_only(3 * DAY), ip_macs={}))
    assert a.classification == "IDENTITY_CHANGE_LIKELY"
    assert a.severity == "INFO"
    assert {"laa_new_mac", "owner_known", "owner_stale"} <= set(a.reasons), a.reasons


def test_same_vendor_new_mac_replacing_a_stale_owner_is_identity_change():
    ctx = _ctx(facts=_owner_only(2 * DAY), ip_macs={},
               vendors={SAMSUNG: "Samsung Electronics Co.,Ltd",
                        NEW_SAMSUNG: "SAMSUNG ELECTRO-MECHANICS"})
    a = assess(_takeover(new=NEW_SAMSUNG), ctx)
    assert a.classification == "IDENTITY_CHANGE_LIKELY"
    assert "same_vendor" in a.reasons


def test_owner_seen_recently_stays_uncertain_warning():
    a = assess(_takeover(new=NEW_PRIVACY), _ctx(facts=_owner_only(2 * 3600), ip_macs={}))
    assert a.classification == "UNCERTAIN"
    assert a.severity == "WARNING"


def test_unknown_owner_stays_uncertain():
    a = assess(_takeover(new=NEW_PRIVACY), _ctx(facts={}, ip_macs={}))
    assert a.classification == "UNCERTAIN"
    assert a.severity == "WARNING"


def test_different_vendor_real_oui_stays_uncertain():
    ctx = _ctx(facts=_owner_only(3 * DAY), ip_macs={},
               vendors={SAMSUNG: "Samsung Electronics Co.,Ltd",
                        NEW_SAMSUNG: "Raspberry Pi Trading Ltd"})
    a = assess(_takeover(new=NEW_SAMSUNG), ctx)
    assert a.classification == "UNCERTAIN"


def test_no_history_at_all_stays_uncertain():
    a = assess(_takeover(), None)
    assert a.classification == "UNCERTAIN"
    assert a.severity == "WARNING"


# ── User marks ("known device identity change") ──────────────────────────────

def test_marked_pair_is_suppressed():
    a = assess(_takeover(new=NEW_PRIVACY), _ctx(facts={}, ip_macs={}, marks={(IP, NEW_PRIVACY)}))
    assert a.suppressed
    assert a.severity == "INFO"
    assert "user_marked" in a.reasons


def test_mark_is_per_ip_mac_pair():
    a = assess(_takeover(new=NEW_PRIVACY),
               _ctx(facts={}, ip_macs={}, marks={("192.168.68.99", NEW_PRIVACY)}))
    assert not a.suppressed
    assert a.classification == "UNCERTAIN"


# ── Gratuitous ARP noise, MAC clone ──────────────────────────────────────────

def _grat(self_announce):
    return SpoofEvent(event_type="GRAT_FLOOD", attacker_mac=SAMSUNG, attacker_ip=IP,
                      victim_ip=IP, original_mac="", self_announce=self_announce)


def test_device_reannouncing_its_own_address_is_info():
    a = assess(_grat(True), _ctx())
    assert a.severity == "INFO"
    assert "self_announce" in a.reasons


def test_gratuitous_flood_for_a_conflicting_binding_stays_warning():
    assert assess(_grat(False), _ctx()).severity == "WARNING"


def test_plain_mac_clone_stays_warning():
    evt = SpoofEvent(event_type="MAC_CLONE", attacker_mac=TAB, attacker_ip=IP,
                     victim_ip="192.168.68.59", original_mac=TAB)
    assert assess(evt, _ctx()).severity == "WARNING"


# ── Batch folding: a later event in the same window escalates an earlier one ─

def test_batch_dual_claim_escalates_the_earlier_takeover():
    from modules.arp_identity_triage import assess_events

    takeover = _takeover()
    dual = _takeover()
    dual.event_type = "DUAL_CLAIM"
    assess_events([takeover, dual], _ctx())
    assert takeover.assessment.classification == "MITM_SUSPECTED"
    assert "VETO_concurrent" in takeover.assessment.reasons


def test_batch_mac_clone_by_the_new_owner_escalates_the_takeover():
    from modules.arp_identity_triage import assess_events

    takeover = _takeover()
    clone = SpoofEvent(event_type="MAC_CLONE", attacker_mac=TAB, attacker_ip=IP,
                       victim_ip="192.168.68.59", original_mac=TAB)
    assess_events([takeover, clone], _ctx())
    assert "VETO_multi_ip" in takeover.assessment.reasons
    assert clone.assessment.severity == "CRITICAL"


def test_batch_without_related_events_keeps_the_benign_verdict():
    from modules.arp_identity_triage import assess_events

    takeover = _takeover()
    assess_events([takeover], _ctx())
    assert takeover.assessment.classification == "ADDRESS_REASSIGNED"


# ── Decision log + plain-English summary ─────────────────────────────────────

def test_every_decision_is_logged_with_its_reasons(caplog):
    import logging
    from modules.arp_identity_triage import assess_events

    with caplog.at_level(logging.INFO, logger="netsentinel.arp_triage"):
        assess_events([_takeover()], _ctx())
    lines = [r.getMessage() for r in caplog.records if r.name == "netsentinel.arp_triage"]
    assert len(lines) == 1
    assert "ADDRESS_REASSIGNED" in lines[0]
    assert IP in lines[0] and TAB in lines[0] and SAMSUNG in lines[0]
    assert "ip_churn_pool" in lines[0]


def test_summary_names_the_device_in_plain_english():
    a = assess(_takeover(), _ctx())
    assert "Galaxy-Tab-A8" in a.summary
    assert "not an attack" in a.summary


# ── Real MetricStore: the producer the app wires in (RULE-DBG5) ──────────────

def _real_store(tmp_path):
    from modules.metric_store import MetricStore

    s = MetricStore(db_path=tmp_path / "triage.db")
    s.upsert_known_device(TAB, ip="192.168.68.59", hostname="Galaxy-Tab-A8", ts=NOW - 6 * DAY)
    s.upsert_known_device(SAMSUNG, ip=IP, hostname="Samsung", vendor="Samsung", ts=NOW - 6 * DAY)
    for n, ip in enumerate(("192.168.68.59", "192.168.68.61", "192.168.68.64")):
        s.record_ip_observation(TAB, ip, ts=NOW - (10 - n) * DAY)
    for mac in (SAMSUNG, "02:a8:f1:3b:93:40", "dc:a6:32:2c:41:c7"):
        s.record_ip_observation(mac, IP, ts=NOW - 20 * DAY)
    return s


def test_store_counts_distinct_macs_at_an_ip(tmp_path):
    s = _real_store(tmp_path)
    try:
        assert s.count_macs_at_ip(IP) == 3
        assert s.count_macs_at_ip("192.168.68.59") == 1
        assert s.count_macs_at_ip("10.9.9.9") == 0
    finally:
        s.close()


def test_context_from_real_store_classifies_the_reference_event(tmp_path):
    from modules.arp_identity_triage import context_from_store

    s = _real_store(tmp_path)
    try:
        ctx = context_from_store(s, known_changes=[], now=lambda: NOW)
        facts = ctx.device_facts(TAB.upper())
        assert facts.known and facts.name == "Galaxy-Tab-A8" and facts.ip_count == 3
        assert ctx.device_facts("aa:aa:aa:aa:aa:aa") is None
        a = assess(_takeover(), ctx)
        assert a.classification == "ADDRESS_REASSIGNED", a.reasons
    finally:
        s.close()


def test_context_from_store_reads_marks_as_ip_mac_pairs(tmp_path):
    from modules.arp_identity_triage import context_from_store

    s = _real_store(tmp_path)
    try:
        ctx = context_from_store(s, known_changes=[{"ip": IP, "mac": NEW_PRIVACY.upper()}])
        assert (IP, NEW_PRIVACY) in ctx.known_changes
    finally:
        s.close()


# ── What still needs the user's attention after triage ───────────────────────

def test_actionable_events_drop_info_rows_and_floods():
    from modules.arp_identity_triage import actionable_events, assess_events

    benign = _takeover()
    gateway = _takeover()
    gateway.event_type = "GATEWAY_HIJACK"
    noise = _grat(True)
    assess_events([benign, gateway, noise], _ctx())
    assert actionable_events([benign, gateway, noise]) == [gateway]


def test_untriaged_events_count_as_actionable():
    from modules.arp_identity_triage import actionable_events

    evt = _takeover()          # assessment never set (no AlertEngine)
    assert actionable_events([evt]) == [evt]


def test_window_verdict_reassures_when_every_change_was_harmless():
    from modules.arp_identity_triage import assess_events, window_verdict

    benign = _takeover()
    assess_events([benign], _ctx())
    text = window_verdict([benign], fallback="1 ARP spoofing event(s) detected. Classic MITM")
    assert "No ARP spoofing detected" in text
    assert "1 harmless address change" in text


def test_window_verdict_keeps_the_alarm_when_anything_is_actionable():
    from modules.arp_identity_triage import assess_events, window_verdict

    gateway = _takeover()
    gateway.event_type = "GATEWAY_HIJACK"
    assess_events([gateway], _ctx())
    assert window_verdict([gateway], fallback="CRITICAL: Gateway") == "CRITICAL: Gateway"
    assert window_verdict([], fallback="No ARP spoofing detected.") == "No ARP spoofing detected."
