"""modules/ipv6_health.py — IPv6 fallback delay (item 3) and IPv6 health (item 4).

Fallback delay: when the system tries IPv6 first and IPv6 is broken, every new
connection waits ~250 ms (Happy Eyeballs) before IPv4 is tried. Measured as
the connect time in the system's own address order against a forced IPv4
connect — e.g. 0.23 s vs 0.02 s on the reference line.
"""
from __future__ import annotations

import socket

import pytest

from modules import ipv6_health as v6

V6A, V6B = "2001:db8::1", "2001:db8::2"
V4A, V4B = "192.0.2.10", "192.0.2.11"


def _ai(family, addr):
    sa = (addr, 443, 0, 0) if family == socket.AF_INET6 else (addr, 443)
    return (family, socket.SOCK_STREAM, 6, "", sa)


def _resolver(order):
    """Fake getaddrinfo: AF_UNSPEC returns ``order``; a family filter returns its subset."""
    def resolve(host, port, family=0, type=0, *a, **k):
        if family in (0, socket.AF_UNSPEC):
            return list(order)
        out = [x for x in order if x[0] == family]
        if not out:
            raise socket.gaierror("no address of that family")
        return out
    return resolve


def _connector(v6_result, v4_ms=20.0):
    calls = []

    def connect(addr, family, timeout):
        calls.append((addr, timeout))
        if family == socket.AF_INET6:
            ok, ms = v6_result
            return ok, min(ms, timeout * 1000.0)
        return True, v4_ms
    connect.calls = calls
    return connect


def test_import():
    assert callable(v6.measure_fallback) and callable(v6.ipv6_findings)


def test_ipv6_first_and_blackholed_costs_the_fallback_delay():
    order = [_ai(socket.AF_INET6, V6A), _ai(socket.AF_INET, V4A)]
    r = v6.measure_fallback("www.example.com", resolve=_resolver(order),
                            connect=_connector((False, 10_000.0)), trials=1)
    assert r.first_family == "ipv6"
    assert r.ipv4_ms == pytest.approx(20.0)
    assert r.ipv6_ms == -1.0
    assert r.system_ms == pytest.approx(v6.ATTEMPT_DELAY_S * 1000.0 + 20.0)
    assert r.penalty_ms == pytest.approx(v6.ATTEMPT_DELAY_S * 1000.0)


def test_ipv6_failing_fast_costs_nothing():
    order = [_ai(socket.AF_INET6, V6A), _ai(socket.AF_INET, V4A)]
    r = v6.measure_fallback("www.example.com", resolve=_resolver(order),
                            connect=_connector((False, 0.4)), trials=1)
    assert r.penalty_ms == pytest.approx(0.4)
    assert v6.ipv6_findings(v6.Ipv6Check(fallback=r)) == []


def test_working_ipv6_first_is_healthy():
    order = [_ai(socket.AF_INET6, V6A), _ai(socket.AF_INET, V4A)]
    r = v6.measure_fallback("www.example.com", resolve=_resolver(order),
                            connect=_connector((True, 22.0)), trials=1)
    assert r.ipv6_ms == pytest.approx(22.0)
    assert r.system_ms == pytest.approx(22.0)
    assert v6.ipv6_findings(v6.Ipv6Check(fallback=r)) == []


def test_ipv4_only_system_order_has_no_penalty():
    order = [_ai(socket.AF_INET, V4A), _ai(socket.AF_INET, V4B)]
    r = v6.measure_fallback("www.example.com", resolve=_resolver(order),
                            connect=_connector((False, 10_000.0)), trials=1)
    assert r.first_family == "ipv4"
    assert r.ipv6_ms is None          # no AAAA offered to this system
    assert r.penalty_ms == pytest.approx(0.0)


def test_trials_take_the_median():
    order = [_ai(socket.AF_INET, V4A)]
    times = iter([30.0, 5.0, 12.0] * 2)

    def connect(addr, family, timeout):
        return True, next(times)
    r = v6.measure_fallback("www.example.com", resolve=_resolver(order), connect=connect, trials=3)
    assert r.ipv4_ms == pytest.approx(12.0)


def test_unresolvable_host_gives_empty_result():
    def resolve(*a, **k):
        raise socket.gaierror("no name")
    r = v6.measure_fallback("nope.invalid", resolve=resolve, trials=1)
    assert r.first_family is None
    assert r.penalty_ms is None
    assert v6.ipv6_findings(v6.Ipv6Check(fallback=r)) == []


def test_fallback_finding_names_both_times_and_the_fix():
    order = [_ai(socket.AF_INET6, V6A), _ai(socket.AF_INET, V4A)]
    r = v6.measure_fallback("www.example.com", resolve=_resolver(order),
                            connect=_connector((False, 10_000.0)), trials=1)
    found = v6.ipv6_findings(v6.Ipv6Check(fallback=r))
    assert [f.category for f in found] == [v6.CAT_IPV6_FALLBACK]
    f = found[0]
    assert "0.27 s" in f.detail and "20 ms" in f.detail
    assert "IPv6" in f.remediation and "gateway" in f.remediation


def test_correlate_includes_ipv6_findings():
    from modules.root_cause_correlator import correlate
    order = [_ai(socket.AF_INET6, V6A), _ai(socket.AF_INET, V4A)]
    r = v6.measure_fallback("www.example.com", resolve=_resolver(order),
                            connect=_connector((False, 10_000.0)), trials=1)
    res = correlate(ipv6_check=v6.Ipv6Check(fallback=r))
    assert [f.category for f in res.findings] == [v6.CAT_IPV6_FALLBACK]


# ── IPv6 health: half-working IPv6 and a leftover IPv6 gateway (item 4) ──────

# `route print -6` on a Swedish Windows (labels translated, structure not —
# RULE-WIN23). Captured shape from the reference machine, 2026-12-02.
_ROUTE_PRINT_SV = """===========================================================================
Gränssnittslista
 16...1c ce 51 98 dd 1c ......Realtek 8852BE Wireless LAN WiFi 6 PCI-E NIC
  1...........................Software Loopback Interface 1
===========================================================================

IPv6-routningstabell
===========================================================================
Aktiva vägar:
 Om Mått Nätverksmål                Gateway
 16    286 ::/0                     fe80::3e64:cfff:fee0:2702
 16    286 ::/64                    On-link
  1    331 ::1/128                  On-link
 16    286 fe80::/64                On-link
 16    286 fe80::2a46:6beb:93d5:d681/128
                                    On-link
  1    331 ff00::/8                 On-link
===========================================================================
Beständiga vägar:
  Inga
"""


class _Run:
    def __init__(self, stdout):
        self.stdout = stdout
        self.args = None

    def __call__(self, args, **kw):
        self.args = (args, kw)

        class _R:
            pass
        r = _R()
        r.stdout = self.stdout
        r.returncode = 0
        return r


def test_windows_default_gateway_parsed_by_structure():
    run = _Run(_ROUTE_PRINT_SV)
    assert v6.ipv6_default_gateways(run=run, system="Windows") == ["fe80::3e64:cfff:fee0:2702"]
    args, kw = run.args
    assert args[:2] == ["route", "print"] and "-6" in args
    assert kw.get("encoding") == "oem"          # RULE-WIN21


def test_windows_no_default_route():
    text = _ROUTE_PRINT_SV.replace(" 16    286 ::/0                     fe80::3e64:cfff:fee0:2702\n", "")
    assert v6.ipv6_default_gateways(run=_Run(text), system="Windows") == []


def test_linux_and_macos_default_gateway(monkeypatch):
    linux = "default via fe80::1 dev wlan0 proto ra metric 600 pref medium\n"
    assert v6.ipv6_default_gateways(run=_Run(linux), system="Linux") == ["fe80::1"]
    monkeypatch.setattr(v6.netlink, "gateways6", lambda: ["fe80::1"])
    assert v6.ipv6_default_gateways(system="Linux") == ["fe80::1"], "a snap may not start ip, and was told of a fault"
    mac = ("Routing tables\n\nInternet6:\nDestination   Gateway   Flags   Netif Expire\n"
           "default       fe80::1%en0   UGcg   en0\n::1   ::1   UHL   lo0\n")
    assert v6.ipv6_default_gateways(run=_Run(mac), system="Darwin") == ["fe80::1%en0"]


def test_default_gateway_lookup_failure_returns_empty():
    def boom(*a, **k):
        raise OSError("route missing")
    assert v6.ipv6_default_gateways(run=boom, system="Windows") == []


def test_global_addresses_ignore_link_local_ula_and_loopback():
    import socket as _so

    class A:
        def __init__(self, addr):
            self.family, self.address = _so.AF_INET6, addr

    class S:
        def __init__(self, up):
            self.isup = up
    addrs = {"WiFi": [A("fe80::2a46:6beb:93d5:d681%16"), A("2a02:aa1:1001::1234"),
                      A("fd00::5")],
             "Loopback": [A("::1")],
             "Down": [A("2a02:aa1:1001::9999")]}
    stats = {"WiFi": S(True), "Loopback": S(True), "Down": S(False)}
    assert v6.global_ipv6_addresses(if_addrs=lambda: addrs, if_stats=lambda: stats) == [
        "2a02:aa1:1001::1234"]


def test_half_working_ipv6_finding():
    chk = v6.Ipv6Check(global_addresses=["2a02:aa1:1001::1234"], ping6_ok=False,
                       default_gateways=["fe80::1"])
    found = v6.ipv6_findings(chk)
    assert [f.category for f in found] == [v6.CAT_IPV6_HALF]
    tokens = [t.strip("().,") for t in found[0].detail.split()]   # whole tokens, not substrings
    assert "2a02:aa1:1001::1234" in tokens


def test_working_ipv6_gives_no_health_finding():
    chk = v6.Ipv6Check(global_addresses=["2a02:aa1:1001::1234"], ping6_ok=True,
                       default_gateways=["fe80::1"])
    assert v6.ipv6_findings(chk) == []


def test_leftover_ipv6_gateway_without_address_is_flagged(monkeypatch):
    monkeypatch.setattr(v6.platform, "system", lambda: "Windows")       # whose command it names; for the others: test_words_on_linux.py
    chk = v6.Ipv6Check(global_addresses=[], ping6_ok=None,
                       default_gateways=["fe80::3e64:cfff:fee0:2702"])
    found = v6.ipv6_findings(chk)
    assert [f.category for f in found] == [v6.CAT_IPV6_STALE_GW]
    tokens = [t.strip("().,") for t in found[0].detail.split()]
    assert "fe80::3e64:cfff:fee0:2702" in tokens
    assert "renew6" in found[0].remediation


def test_no_ipv6_at_all_is_fine():
    assert v6.ipv6_findings(v6.Ipv6Check(global_addresses=[], default_gateways=[])) == []


def test_check_pings_ipv6_only_when_there_is_a_global_address():
    pinged = []
    chk = v6.check(fallback_fn=lambda: None, addresses_fn=lambda: [],
                   gateways_fn=lambda: ["fe80::1"], ping_fn=lambda host: pinged.append(host) or 5.0)
    assert pinged == [] and chk.ping6_ok is None
    chk = v6.check(fallback_fn=lambda: None, addresses_fn=lambda: ["2a02:aa1::1"],
                   gateways_fn=lambda: ["fe80::1"], ping_fn=lambda host: pinged.append(host) or -1.0)
    assert pinged == [v6.PING6_TARGET] and chk.ping6_ok is False


def test_health_categories_are_ipv6_categories():
    assert {v6.CAT_IPV6_HALF, v6.CAT_IPV6_STALE_GW} <= v6.IPV6_CATEGORIES
