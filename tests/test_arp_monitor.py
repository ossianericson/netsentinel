"""Tests for modules/arp_monitor.py — ARP spoof/MITM detector."""
from modules.arp_monitor import SCAPY_AVAILABLE, SpoofEvent, ARPScanResult, _build_baseline


def test_import():
    from modules import arp_monitor as m
    assert hasattr(m, "SCAPY_AVAILABLE")
    assert hasattr(m, "SpoofEvent")
    assert hasattr(m, "ARPScanResult")
    assert hasattr(m, "ARPSniffer")


def test_scapy_available_is_bool():
    assert isinstance(SCAPY_AVAILABLE, bool)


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
        "modules.arp_monitor.subprocess.check_output",
        lambda *a, **kw: b"Internet Address  Physical Address\n192.168.1.1  aa-bb-cc-dd-ee-ff",
    )
    result = _build_baseline()
    assert isinstance(result, dict)


def test_build_baseline_graceful_failure(monkeypatch):
    import subprocess
    monkeypatch.setattr(
        "modules.arp_monitor.subprocess.check_output",
        lambda *a, **kw: (_ for _ in ()).throw(subprocess.CalledProcessError(1, "arp")),
    )
    result = _build_baseline()
    assert isinstance(result, dict)


# ── Live facts the identity triage reads, produced by the real sniffer ───────
# Stub packets go through the real ARPSniffer._handle(); the scapy layer
# classes are replaced by markers so this runs with or without scapy.

import pytest
from types import SimpleNamespace

from modules import arp_monitor
from modules.arp_monitor import ARPSniffer

OWNER = "64:e7:d8:6f:81:de"
NEWCOMER = "ce:61:8e:b7:91:5b"
VICTIM_IP = "192.168.68.63"


class _Pkt:
    def __init__(self, op, mac, psrc, pdst):
        self._arp = SimpleNamespace(op=op, hwsrc=mac, psrc=psrc, pdst=pdst)

    def haslayer(self, _layer):
        return True

    def __getitem__(self, _layer):
        return self._arp


def _reply(mac, ip):
    return _Pkt(2, mac, ip, "192.168.68.10")


def _grat(mac, ip):
    return _Pkt(1, mac, ip, ip)


@pytest.fixture
def sniff(monkeypatch):
    monkeypatch.setattr(arp_monitor, "ARP", object(), raising=False)
    monkeypatch.setattr(arp_monitor, "Ether", object(), raising=False)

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
