"""Tests for modules/arp_monitor.py — ARP spoof/MITM detector."""
from modules.arp_monitor import SpoofEvent, ARPScanResult, _build_baseline


def test_import():
    from modules import arp_monitor as m
    assert hasattr(m, "SpoofEvent")
    assert hasattr(m, "ARPScanResult")
    assert hasattr(m, "ARPSniffer")


def test_spoof_event_fields():
    ev = SpoofEvent(
        event_type="ip_takeover",
        attacker_mac="11:22:33:44:55:66",
        attacker_ip="192.168.1.100",
        victim_ip="192.168.1.1",
        original_mac="aa:bb:cc:dd:ee:ff",
    )
    assert ev.event_type == "ip_takeover"
    assert ev.attacker_mac == "11:22:33:44:55:66"
    assert ev.victim_ip == "192.168.1.1"
    assert ev.original_mac == "aa:bb:cc:dd:ee:ff"


def test_arp_scan_result_defaults():
    r = ARPScanResult(events=[], baseline={})
    assert r.events == []
    assert r.total_arp_packets == 0
    assert r.plain_verdict == ""


def test_build_baseline_returns_dict(monkeypatch):
    monkeypatch.setattr(
        "modules.utils_net.subprocess.check_output",
        lambda *a, **kw: b"Internet Address  Physical Address\n192.168.1.1  aa-bb-cc-dd-ee-ff",
    )
    result = _build_baseline()
    assert isinstance(result, dict)


def test_build_baseline_graceful_failure(monkeypatch):
    import subprocess
    monkeypatch.setattr(
        "modules.utils_net.subprocess.check_output",
        lambda *a, **kw: (_ for _ in ()).throw(subprocess.CalledProcessError(1, "arp")),
    )
    result = _build_baseline()
    assert isinstance(result, dict)


# ── Live facts the identity triage reads, produced by the real sniffer ───────
# What nethelper reads from an ARP packet goes through the real ARPSniffer._handle().

import pytest

from modules import arp_monitor
from modules.arp_monitor import ARPSniffer
from tests._frames import facts

OWNER = "64:e7:d8:6f:81:de"
NEWCOMER = "ce:61:8e:b7:91:5b"
VICTIM_IP = "192.168.68.63"


def _arp(op, mac, psrc, pdst):
    from nethelper import frames
    asks = frames.arp_request(mac, psrc, pdst)
    [fact] = facts("arp", asks[:21] + bytes([op]) + asks[22:])
    return fact


def _reply(mac, ip):
    return _arp(2, mac, ip, "192.168.68.10")


def _grat(mac, ip):
    return _arp(1, mac, ip, ip)


@pytest.fixture
def sniff():
    def _make(baseline):
        events = []
        s = ARPSniffer(baseline=baseline, gateway_ip="192.168.68.1",
                       on_event=events.append, on_error=lambda m: None)
        return s, events
    return _make


def test_first_takeover_carries_its_live_facts(sniff):
    s, events = sniff({VICTIM_IP: OWNER})
    s._handle(_reply(NEWCOMER, VICTIM_IP))
    assert [e.event_type for e in events] == ["IP_TAKEOVER"]
    e = events[0]
    assert e.flip_count == 1
    assert e.concurrent_claim is False
    assert e.attacker_other_ips == []


def test_displaced_owner_answering_again_is_one_dual_claim(sniff):
    s, events = sniff({VICTIM_IP: OWNER})
    s._handle(_reply(NEWCOMER, VICTIM_IP))
    s._handle(_reply(OWNER, VICTIM_IP))       # the real owner is still here
    s._handle(_reply(NEWCOMER, VICTIM_IP))    # poisoner re-asserts
    s._handle(_reply(OWNER, VICTIM_IP))
    types = [e.event_type for e in events]
    assert types == ["IP_TAKEOVER", "DUAL_CLAIM"], types
    dual = events[1]
    assert dual.concurrent_claim is True
    assert dual.flip_count == 2
    assert {dual.attacker_mac, dual.original_mac} == {OWNER, NEWCOMER}


def test_newcomer_keeping_its_own_address_is_flagged(sniff):
    s, events = sniff({VICTIM_IP: OWNER})
    s._handle(_reply(NEWCOMER, "192.168.68.59"))   # its own address
    s._handle(_reply(NEWCOMER, VICTIM_IP))          # ...and the victim's
    takeover = next(e for e in events if e.event_type == "IP_TAKEOVER")
    clone = next(e for e in events if e.event_type == "MAC_CLONE")
    assert takeover.attacker_other_ips == ["192.168.68.59"]
    assert clone.related_takeover is True


def test_mac_clone_after_takeover_is_related(sniff):
    s, events = sniff({VICTIM_IP: OWNER})
    s._handle(_reply(NEWCOMER, VICTIM_IP))
    s._handle(_reply(NEWCOMER, "192.168.68.59"))
    clone = next(e for e in events if e.event_type == "MAC_CLONE")
    assert clone.related_takeover is True


def test_plain_mac_clone_is_not_related_to_a_takeover(sniff):
    s, events = sniff({})
    s._handle(_reply(NEWCOMER, "192.168.68.59"))
    s._handle(_reply(NEWCOMER, "192.168.68.60"))
    clone = next(e for e in events if e.event_type == "MAC_CLONE")
    assert clone.related_takeover is False


def test_flip_count_grows_with_each_new_owner(sniff):
    s, events = sniff({VICTIM_IP: OWNER})
    for mac in ("02:00:00:00:00:01", "02:00:00:00:00:02", "02:00:00:00:00:03"):
        s._handle(_reply(mac, VICTIM_IP))
    assert [e.flip_count for e in events if e.event_type == "IP_TAKEOVER"] == [1, 2, 3]


def test_gratuitous_flood_of_own_binding_is_self_announce(sniff):
    s, events = sniff({VICTIM_IP: OWNER})
    for _ in range(5):
        s._handle(_grat(OWNER, VICTIM_IP))
    assert [e.event_type for e in events] == ["GRAT_FLOOD"]
    assert events[0].self_announce is True


def test_gratuitous_flood_for_someone_elses_address_is_not_self_announce(sniff):
    s, events = sniff({VICTIM_IP: OWNER})
    for _ in range(5):
        s._handle(_grat(NEWCOMER, VICTIM_IP))
    flood = next(e for e in events if e.event_type == "GRAT_FLOOD")
    assert flood.self_announce is False


# ── RULE-ARP1: a gratuitous announcement is a claim like any reply ──────────

def test_gratuitous_arp_for_another_devices_ip_is_a_takeover(sniff):
    s, events = sniff({VICTIM_IP: OWNER})
    s._handle(_grat(NEWCOMER, VICTIM_IP))
    assert [e.event_type for e in events] == ["IP_TAKEOVER"]
    assert events[0].original_mac == OWNER
    assert events[0].attacker_mac == NEWCOMER


def test_gratuitous_arp_for_the_gateway_ip_is_a_hijack(sniff):
    gw_ip, gw_mac = "192.168.68.1", "aa:bb:cc:00:00:01"
    s, events = sniff({gw_ip: gw_mac})
    s._handle(_grat(NEWCOMER, gw_ip))
    assert [e.event_type for e in events] == ["GATEWAY_HIJACK"]
    assert events[0].original_mac == gw_mac


def test_owner_reannouncing_after_a_gratuitous_takeover_is_a_dual_claim(sniff):
    s, events = sniff({VICTIM_IP: OWNER})
    s._handle(_grat(NEWCOMER, VICTIM_IP))
    s._handle(_grat(OWNER, VICTIM_IP))
    assert [e.event_type for e in events] == ["IP_TAKEOVER", "DUAL_CLAIM"]
    assert events[1].concurrent_claim is True


@pytest.mark.parametrize("mac", ["00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF"])
@pytest.mark.parametrize("ip", [VICTIM_IP, "192.168.68.1"])
@pytest.mark.parametrize("claim", [_reply, _grat])
def test_a_placeholder_mac_never_owns_an_address(sniff, claim, ip, mac):
    """2026-12-16 and 2026-12-27: 00:00:00:00:00:00 "answered" for a device, and its real
    reply right after read as a CRITICAL man-in-the-middle attack."""
    s, events = sniff({ip: OWNER})
    for _ in range(6):                       # enough for the flood and clone checks too
        s._handle(claim(mac, ip))
        s._handle(claim(mac, "192.168.68.77"))
        s._handle(_reply(OWNER, ip))
    assert events == []
    assert s.baseline == {ip: OWNER}


def test_a_real_dual_claim_is_still_reported_between_placeholder_packets(sniff):
    s, events = sniff({VICTIM_IP: OWNER})
    for mac in (NEWCOMER, "00:00:00:00:00:00", OWNER):
        s._handle(_reply(mac, VICTIM_IP))
    assert [e.event_type for e in events] == ["IP_TAKEOVER", "DUAL_CLAIM"]
    assert {events[1].attacker_mac, events[1].original_mac} == {OWNER, NEWCOMER}


def test_baseline_leaves_out_placeholder_macs(monkeypatch):
    """An unfinished ARP cache entry made the device's first real reply a takeover."""
    monkeypatch.setattr(arp_monitor, "get_arp_snapshot",
                        lambda: {VICTIM_IP: "00:00:00:00:00:00", "192.168.68.1": OWNER})
    assert _build_baseline() == {"192.168.68.1": OWNER}


# ── The capture itself ────────────────────────────────────────────────────────

def test_the_window_listens_for_arp_and_counts_what_it_heard(monkeypatch):
    from tests._frames import feed
    from nethelper import frames
    asks = frames.arp_request(OWNER, "192.168.68.10", VICTIM_IP)
    monkeypatch.setattr(arp_monitor, "Capture", feed(asks, asks, b"\x00" * 60))
    monkeypatch.setattr(arp_monitor, "get_arp_snapshot", dict)
    monkeypatch.setattr("time.sleep", lambda _s: None)
    r = arp_monitor.scan(duration=1)
    assert (r.total_arp_packets, r.events, r.error) == (2, [], "")
    assert r.plain_verdict.startswith("No ARP spoofing detected")
