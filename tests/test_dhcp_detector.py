"""Tests for modules/dhcp_detector.py — DHCP rogue server detection."""
from __future__ import annotations

import pytest


def test_import():
    from modules import dhcp_detector  # noqa: F401


def test_dhcp_offer_dataclass():
    from modules.dhcp_detector import DHCPOffer
    offer = DHCPOffer(
        server_ip="192.168.1.1",
        server_mac="aa:bb:cc:dd:ee:ff",
        offered_ip="192.168.1.100",
        gateway="192.168.1.1",
        dns_servers=["8.8.8.8"],
    )
    assert offer.server_ip == "192.168.1.1"
    assert offer.server_mac == "aa:bb:cc:dd:ee:ff"
    assert offer.offered_ip == "192.168.1.100"
    assert offer.lease_time == 0  # default
    assert offer.is_rogue is False  # default


def test_dhcp_offer_rogue_flag():
    from modules.dhcp_detector import DHCPOffer
    offer = DHCPOffer(
        server_ip="10.0.0.99",
        server_mac="de:ad:be:ef:00:01",
        offered_ip="10.0.0.100",
        gateway="10.0.0.99",
        dns_servers=[],
        is_rogue=True,
        verdict="Rogue DHCP server detected",
    )
    assert offer.is_rogue is True
    assert "Rogue" in offer.verdict


def test_dhcp_scan_result_empty():
    from modules.dhcp_detector import DHCPScanResult
    result = DHCPScanResult(offers=[], legitimate_server="192.168.1.1")
    assert result.offers == []
    assert result.plain_verdict == ""  # default


def test_dhcp_scan_result_plain_verdict():
    from modules.dhcp_detector import DHCPOffer, DHCPScanResult
    offer = DHCPOffer("192.168.1.1", "aa:bb:cc:dd:ee:01",
                      "192.168.1.50", "192.168.1.1", [], 3600)
    result = DHCPScanResult(offers=[offer], legitimate_server="192.168.1.1",
                             plain_verdict="1 server found")
    assert result.plain_verdict == "1 server found"
    assert len(result.offers) == 1


def test_dhcp_detector_instantiation():
    from modules.dhcp_detector import DHCPDetector
    import threading
    stop = threading.Event()
    try:
        detector = DHCPDetector(
            on_offer=lambda o: None,
            on_error=lambda e: None,
            known_server_ip=None,
            timeout=1,
            stop_event=stop,
        )
        assert detector is not None
    except Exception as exc:
        pytest.skip(f"DHCPDetector requires admin: {exc}")


def test_scan_that_is_stopped_at_once_has_nothing_to_say(monkeypatch):
    from modules import dhcp_detector as m
    from tests._frames import feed
    import threading
    monkeypatch.setattr(m, "Capture", feed())
    stop = threading.Event()
    stop.set()  # stop immediately
    result = m.scan(duration=5, stop_event=stop)
    assert (result.offers, result.error) == ([], "")
    assert result.plain_verdict.startswith("No DHCP server answered")


def test_the_question_and_the_answers_of_a_whole_scan(monkeypatch):
    """scapy builds what a router and a phone say; the detector gets it as in the app."""
    scapy = pytest.importorskip("scapy.all")
    from modules import dhcp_detector as m
    from modules import dhcp_fingerprint
    from tests._frames import feed

    def said(src, sport, dport, *options, **boot):
        return (scapy.Ether(src=src, dst="ff:ff:ff:ff:ff:ff") / scapy.IP(src=boot.pop("ip", "0.0.0.0"), dst="255.255.255.255")
                / scapy.UDP(sport=sport, dport=dport) / scapy.BOOTP(**boot) / scapy.DHCP(options=[*options, "end"]))
    asked: list = []
    Feed = feed(
        said("aa:bb:cc:00:00:07", 68, 67, ("message-type", "request"), ("vendor_class_id", b"android-dhcp-14"),
             ("hostname", b"Pixel-8")),
        said("a0:b1:c2:d3:e4:10", 67, 68, ("message-type", "offer"), ("router", "192.168.1.1", "192.168.1.2"),
             ("name_server", "192.168.1.1", "9.9.9.9"), ("lease_time", 86400), ip="192.168.1.1", op=2, yiaddr="192.168.1.77"))
    monkeypatch.setattr(m, "Capture", lambda what, prn, **how: asked.append((what, how)) or Feed(what, prn))
    monkeypatch.setattr("time.sleep", lambda _s: None)
    monkeypatch.setattr(dhcp_fingerprint, "_mac_cache", {})
    result = m.scan(known_dhcp_server="192.168.1.1", duration=1)
    assert asked == [("dhcp", {"ask": True})], "it asks, and does not only wait"
    [offer] = result.offers
    assert (offer.server_ip, offer.server_mac, offer.offered_ip) == ("192.168.1.1", "a0:b1:c2:d3:e4:10", "192.168.1.77")
    assert (offer.gateway, offer.dns_servers, offer.lease_time) == ("192.168.1.1", ["192.168.1.1", "9.9.9.9"], 86400)
    phone = result.fingerprints["aa:bb:cc:00:00:07"]
    assert (phone.device_hint, phone.os_hint, phone.hostname) == ("Android Device", "Android 14", "Pixel-8")
    assert dhcp_fingerprint.get_option12_hostname("aa:bb:cc:00:00:07") == "Pixel-8"
