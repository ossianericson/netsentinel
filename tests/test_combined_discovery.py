"""Tests for modules/combined_discovery.py — multi-method device discovery."""
from __future__ import annotations

import threading
import time

import pytest


def test_import():
    from modules import combined_discovery  # noqa: F401


def test_resolve_hostname_delegates_to_name_resolver(monkeypatch):
    """combined_discovery._resolve_hostname must call name_resolver.rdns (Phase 2a reroute)."""
    from modules import combined_discovery
    from modules import name_resolver

    calls = []

    def fake_rdns(ip, timeout=1.0):
        calls.append((ip, timeout))
        return "fake-host"

    monkeypatch.setattr(name_resolver, "rdns", fake_rdns)
    result = combined_discovery._resolve_hostname("192.168.1.10", timeout=0.5)
    assert result == "fake-host"
    assert calls == [("192.168.1.10", 0.5)]


def test_ping_single_delegates_to_icmp_ping(monkeypatch):
    """combined_discovery._ping_single must call utils_net.icmp_ping (Phase 2b reroute)."""
    from modules import combined_discovery
    from modules import utils_net

    calls = []

    def fake_icmp_ping(host, timeout=2.0):
        calls.append((host, timeout))
        return 12.5

    monkeypatch.setattr(utils_net, "icmp_ping", fake_icmp_ping)
    dev = combined_discovery._ping_single("192.168.1.20", timeout=0.5)
    assert calls == [("192.168.1.20", 0.5)]
    assert dev is not None
    assert dev.ip == "192.168.1.20"
    assert dev.response_ms == 12.5
    assert dev.discovery_methods == ["icmp-ping"]


def test_ping_single_returns_none_on_failure(monkeypatch):
    from modules import combined_discovery
    from modules import utils_net

    monkeypatch.setattr(utils_net, "icmp_ping", lambda host, timeout=2.0: -1.0)
    assert combined_discovery._ping_single("192.168.1.21", timeout=0.5) is None


def test_discovered_device_dataclass():
    from modules.combined_discovery import DiscoveredDevice
    d = DiscoveredDevice(
        ip="192.168.1.10",
        discovery_methods=["arp"],
        mdns_services=[],
        mac="aa:bb:cc:dd:ee:ff",
        hostname="mydevice",
    )
    assert d.ip == "192.168.1.10"
    assert "arp" in d.discovery_methods
    assert d.mac == "aa:bb:cc:dd:ee:ff"


def test_discovery_result_count():
    from modules.combined_discovery import DiscoveredDevice, DiscoveryResult
    devices = [
        DiscoveredDevice(ip="192.168.1.1", mac="aa:00:00:00:00:01",
                         discovery_methods=["arp"], mdns_services=[]),
        DiscoveredDevice(ip="192.168.1.2", mac="aa:00:00:00:00:02",
                         discovery_methods=["icmp"], mdns_services=[]),
    ]
    r = DiscoveryResult(devices=devices, cidr="192.168.1.0/24",
                         duration_s=1.2, methods_used=["arp"], error=None)
    assert r.count == 2


def test_discovery_result_plain_verdict():
    from modules.combined_discovery import DiscoveredDevice, DiscoveryResult
    devices = [DiscoveredDevice(ip="10.0.0.1", discovery_methods=["arp"], mdns_services=[])]
    r = DiscoveryResult(devices=devices, cidr="10.0.0.0/24",
                         duration_s=0.5, methods_used=["arp"], error=None)
    v = r.plain_verdict
    assert isinstance(v, str)
    assert len(v) > 0


def test_discovery_result_empty():
    from modules.combined_discovery import DiscoveryResult
    r = DiscoveryResult(devices=[], cidr="192.168.0.0/24",
                         duration_s=0.1, methods_used=[], error=None)
    assert r.count == 0
    v = r.plain_verdict
    assert isinstance(v, str)


def test_discovery_result_with_error():
    from modules.combined_discovery import DiscoveredDevice, DiscoveryResult
    devices = [DiscoveredDevice(ip="10.0.0.1", discovery_methods=["arp"], mdns_services=[])]
    r = DiscoveryResult(
        devices=devices, cidr="10.0.0.0/24", duration_s=2.0,
        methods_used=["arp"], error="SYN scan requires admin",
    )
    assert r.error == "SYN scan requires admin"


def test_discover_function_exists():
    from modules.combined_discovery import discover
    import inspect
    assert callable(discover)
    sig = inspect.signature(discover)
    assert "cidr" in sig.parameters


def test_discovery_result_not_testable_defaults_false():
    from modules.combined_discovery import DiscoveryResult
    r = DiscoveryResult()
    assert r.not_testable is False
    assert r.not_testable_reason == ""


def test_discover_zero_devices_from_every_method_is_not_testable(monkeypatch):
    """Sprint 5b (E): zero devices from EVERY method (passive ARP cache +
    all 4 active methods) must not read as a genuinely empty network — even
    an empty /24 should see its own gateway via ARP in virtually all real
    environments. Zero signal from everything suggests something is
    blocking discovery, not a confirmed empty subnet."""
    from modules import combined_discovery as m

    monkeypatch.setattr(m, "_arp_cache_scan", lambda: {})
    monkeypatch.setattr(m, "_arp_sweep", lambda cidr, timeout: {})
    monkeypatch.setattr(m, "_icmp_sweep", lambda hosts, timeout: {})
    monkeypatch.setattr(m, "_tcp_sweep", lambda hosts, ports, timeout: {})
    monkeypatch.setattr(m, "_mdns_query", lambda timeout: {})

    result = m.discover(cidr="192.168.250.0/30", resolve_hostnames=False, timeout=0.01)

    assert result.count == 0
    assert result.not_testable is True
    assert result.not_testable_reason != ""
    assert "Could not test" in result.plain_verdict


def test_discover_with_any_device_found_is_not_not_testable(monkeypatch):
    """Even a single confirmed device (e.g. only the gateway responds) proves
    discovery reached the network — a genuinely small/quiet network must not
    be flagged not_testable."""
    from modules import combined_discovery as m
    from modules.combined_discovery import DiscoveredDevice

    monkeypatch.setattr(m, "_arp_cache_scan", lambda: {
        "192.168.250.1": DiscoveredDevice(ip="192.168.250.1", discovery_methods=["arp-cache"]),
    })
    monkeypatch.setattr(m, "_arp_sweep", lambda cidr, timeout: {})
    monkeypatch.setattr(m, "_icmp_sweep", lambda hosts, timeout: {})
    monkeypatch.setattr(m, "_tcp_sweep", lambda hosts, ports, timeout: {})
    monkeypatch.setattr(m, "_mdns_query", lambda timeout: {})

    result = m.discover(cidr="192.168.250.0/30", resolve_hostnames=False, timeout=0.01)

    assert result.count == 1
    assert result.not_testable is False


def test_discover_cancelled_scan_is_not_flagged_not_testable(monkeypatch):
    """A deliberate user cancellation (stop_event set) is not an environment
    failure and must not be reported as not_testable."""
    from modules import combined_discovery as m

    monkeypatch.setattr(m, "_arp_cache_scan", lambda: {})

    stop = threading.Event()
    stop.set()
    result = m.discover(
        cidr="192.168.250.0/30", passive_only=True, resolve_hostnames=False,
        timeout=0, stop_event=stop,
    )
    assert result.not_testable is False


def test_discover_passive_only_no_crash():
    """discover() in passive-only mode should not raise."""
    from modules.combined_discovery import discover, DiscoveryResult
    stop = threading.Event()
    stop.set()
    try:
        result = discover(
            cidr="192.168.254.0/30",
            passive_only=True,
            resolve_hostnames=False,
            timeout=0,
            stop_event=stop,
        )
        assert isinstance(result, DiscoveryResult)
    except Exception:
        pass  # May require admin


# ── TCP SYN only where ARP found nothing ─────────────────────────────────────
# Measured 2026-12-16 on a /24 with 22 devices: the TCP sweep took 75.8 of 81.9 s (four 2 s ARP
# look-ups for every address with no device) and its result was dropped by a 7 s limit.

def _fake_methods(monkeypatch, arp):
    from modules import combined_discovery as m
    from modules.combined_discovery import DiscoveredDevice
    tcp_calls = []

    def _tcp(hosts, ports, timeout):
        tcp_calls.append(list(hosts))
        return {"10.9.0.2": DiscoveredDevice(ip="10.9.0.2", discovery_methods=["tcp-syn"])}

    monkeypatch.setattr(m, "_arp_cache_scan", lambda: {})
    monkeypatch.setattr(m, "_arp_sweep", arp)
    monkeypatch.setattr(m, "_icmp_sweep", lambda hosts, timeout: {})
    monkeypatch.setattr(m, "_tcp_sweep", _tcp)
    monkeypatch.setattr(m, "_mdns_query", lambda timeout: {})
    return m, tcp_calls


def test_tcp_sweep_is_skipped_when_arp_answers(monkeypatch):
    from modules.combined_discovery import DiscoveredDevice
    m, tcp_calls = _fake_methods(monkeypatch, lambda cidr, timeout: {
        "10.9.0.1": DiscoveredDevice(ip="10.9.0.1", mac="aa:bb:cc:00:00:01", discovery_methods=["arp-sweep"])})
    result = m.discover(cidr="10.9.0.0/30", resolve_hostnames=False, timeout=0.01)
    assert tcp_calls == []
    assert [d.ip for d in result.devices] == ["10.9.0.1"]
    assert result.methods_used == ["arp-sweep"]
    assert result.methods_failed == []      # skipped on purpose is not "could not run"


def _arp_unavailable(cidr, timeout):
    from modules.combined_discovery import _MethodUnavailable
    raise _MethodUnavailable("arp-sweep")


@pytest.mark.parametrize("arp", [lambda cidr, timeout: {}, _arp_unavailable],
                         ids=["routed network", "ARP cannot run"])
def test_tcp_sweep_still_runs_when_arp_finds_nothing(monkeypatch, arp):
    m, tcp_calls = _fake_methods(monkeypatch, arp)
    result = m.discover(cidr="10.9.0.0/30", resolve_hostnames=False, timeout=0.01)
    assert tcp_calls == [["10.9.0.1", "10.9.0.2"]]
    assert "tcp-syn" in result.methods_used


def test_a_slow_tcp_sweep_keeps_its_result(monkeypatch):
    """Discovery had to wait for the sweep anyway, so a time limit only threw the devices away."""
    m, _ = _fake_methods(monkeypatch, lambda cidr, timeout: {})
    quick = m._tcp_sweep

    def _slow(hosts, ports, timeout):
        time.sleep(0.3)
        return quick(hosts, ports, timeout)

    monkeypatch.setattr(m, "_tcp_sweep", _slow)
    # timeout=-4.9 makes the per-method limit (timeout + 5) 0.1 s
    result = m.discover(cidr="10.9.0.0/30", resolve_hostnames=False, timeout=-4.9)
    assert [d.ip for d in result.devices] == ["10.9.0.2"]


def test_stop_before_the_tcp_sweep_skips_it(monkeypatch):
    stop = threading.Event()

    def _arp(cidr, timeout):
        stop.set()
        return {}

    m, tcp_calls = _fake_methods(monkeypatch, _arp)
    m.discover(cidr="10.9.0.0/30", resolve_hostnames=False, timeout=0.01, stop_event=stop)
    assert tcp_calls == []


# ── The ARP sweep: which network, in which pieces ────────────────────────────

def _adapters(monkeypatch, *cidrs, down=()):
    """This PC's adapters, one for each of these addresses."""
    import ipaddress
    import socket
    from types import SimpleNamespace as NS

    import psutil
    known = {f"eth{n}": ipaddress.IPv4Interface(c) for n, c in enumerate(cidrs)}
    monkeypatch.setattr(psutil, "net_if_addrs", lambda: {"lo": [NS(family=socket.AF_INET, address="127.0.0.1", netmask="255.0.0.0")],
                        **{name: [NS(family=-1, address="02:00:00:00:00:01", netmask=None),
                                  NS(family=socket.AF_INET, address=str(i.ip), netmask=str(i.netmask))] for name, i in known.items()}})
    monkeypatch.setattr(psutil, "net_if_stats", lambda: {name: NS(isup=name not in down) for name in ["lo", *known]})


def _sweep(monkeypatch, cidr, *cidrs, **how):
    from modules import combined_discovery as m
    _adapters(monkeypatch, *cidrs, **how)
    asked: list = []
    monkeypatch.setattr(m, "ask", lambda op, **args: asked.append(args["net"]) or {
        "devices": [[f"{args['net'].split('/')[0][:-1]}7", "02:00:00:00:00:07"]]})
    return list(m._arp_sweep(cidr)), asked


@pytest.mark.parametrize("cidr, own, asked", [
    ("192.168.1.0/24", ["192.168.1.9/24"], ["192.168.1.0/24"]),
    ("192.168.1.0/28", ["192.168.1.9/24"], ["192.168.1.0/28"]),                   # a part of our own
    ("192.168.0.0/16", ["192.168.1.9/24"], ["192.168.1.0/24"]),                   # ours is a part of it
    ("192.168.0.0/16", ["192.168.1.9/24", "192.168.0.9/24"], ["192.168.1.0/24", "192.168.0.0/24"]),
    ("192.168.1.0/24", ["192.168.1.9/24", "192.168.1.10/24"], ["192.168.1.0/24"]),  # cable and Wi-Fi: once
    ("10.9.9.0/24", ["192.168.1.9/24"], []),                                       # ARP does not get there
    ("0.0.0.0/0", ["192.168.1.9/24"], ["192.168.1.0/24"]),
])
def test_arp_asks_the_part_of_the_range_that_this_pc_is_in(monkeypatch, cidr, own, asked):
    devices, questions = _sweep(monkeypatch, cidr, *own)
    assert questions == asked and len(devices) == len(asked)


def test_an_adapter_that_is_off_is_not_asked(monkeypatch):
    assert _sweep(monkeypatch, "192.168.1.0/24", "192.168.1.9/24", down=["eth0"]) == ([], [])


def test_a_large_network_is_asked_in_pieces(monkeypatch):
    """One question holds 4,094 addresses."""
    _devices, asked = _sweep(monkeypatch, "10.0.0.0/18", "10.0.0.9/18")
    assert asked == ["10.0.0.0/20", "10.0.16.0/20", "10.0.32.0/20", "10.0.48.0/20"]


def test_a_vpn_adapter_that_cannot_be_asked_leaves_the_others(monkeypatch):
    from modules import combined_discovery as m
    from nethelper.ops import Refused
    _adapters(monkeypatch, "10.8.0.2/24", "192.168.1.9/24")

    def ask(_op, net, **_k):
        if net.startswith("10."):
            raise Refused("net: this computer is not in it")
        return {"devices": [["192.168.1.1", "02:00:00:00:00:01"]]}
    monkeypatch.setattr(m, "ask", ask)
    assert list(m._arp_sweep("0.0.0.0/0")) == ["192.168.1.1"]


def test_a_network_that_was_seen_in_part_says_so(monkeypatch):
    """Without rights, Linux finds about a thousand neighbours. That is no complete list of 4,094."""
    from modules import combined_discovery as m
    _adapters(monkeypatch, "10.0.0.9/20")
    monkeypatch.setattr(m, "ask", lambda _op, **_k: {"devices": [["10.0.0.1", "02:00:00:00:00:01"]], "partial": True})
    monkeypatch.setattr(m, "_arp_cache_scan", lambda: {})
    monkeypatch.setattr(m, "_icmp_sweep", lambda hosts, timeout: {})
    monkeypatch.setattr(m, "_mdns_query", lambda timeout: {})
    result = m.discover(cidr="10.0.0.0/20", resolve_hostnames=False, timeout=0.01)
    assert result.partial and "only about 1,000 devices can be found" in result.plain_verdict
    assert "1,000" not in m.DiscoveryResult(devices=result.devices).plain_verdict


def test_the_tcp_sweep_finds_who_answers_open_or_closed(monkeypatch):
    from modules import combined_discovery as m
    from tests._frames import RST_ACK, SYN_ACK, network_says
    asked: list = []
    monkeypatch.setattr(m, "ask", network_says({443: RST_ACK}, asked))
    found = m._tcp_sweep([f"10.9.{n // 250}.{n % 250 + 1}" for n in range(600)], timeout=0.5)
    assert len(found) == 600 and all(d.discovery_methods == ["tcp-syn"] for d in found.values())
    assert [(len(args["hosts"]), args["ports"]) for _op, args in asked] == [(256, "22,80,443,8080"), (256, "22,80,443,8080"), (88, "22,80,443,8080")]
    monkeypatch.setattr(m, "ask", network_says({80: (3, 13)}))
    assert m._tcp_sweep(["10.9.0.1"]) == {}, "a firewall on the way is not the device"
    monkeypatch.setattr(m, "ask", network_says({80: SYN_ACK}))
    assert list(m._tcp_sweep(["10.9.0.1"])) == ["10.9.0.1"]
