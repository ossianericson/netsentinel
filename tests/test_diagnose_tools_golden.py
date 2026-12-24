"""Golden cases for the Diagnose pages (trust work, phase A4): known input, known answer.

What's Wrong? and the Root Cause Correlator, ISP or router, Service Diagnostics, Hop-by-Hop
Trace, DNS Benchmark. Each case reproduces a wrong answer v2.8.0 gave.
"""
from __future__ import annotations

import struct
from types import SimpleNamespace

import pytest

from modules import network_diagnostics as nd
from modules import service_diagnostics as sd
from modules import service_diagnostics_probes as probes
from modules.isp_vs_router_test import HopResult, _build_verdict
from modules.root_cause_correlator import correlate

GW = "192.168.1.1"


# ── What's Wrong? / Root Cause Correlator ─────────────────────────────────────

def _diag(gateway=True, outside=True, http=True, dns=(True, True, True, True), hops=()):
    def ping(host, ip, ok):
        return nd.PingResult(host, ip, 5.0 if ok else -1.0, "OK" if ok else "FAIL")
    names = [("System DNS", ""), ("Cloudflare", "1.1.1.1"), ("Google", "8.8.8.8"), ("Quad9", "9.9.9.9")]
    return nd.DiagnosticsResult(
        ping_results=[ping("Gateway", GW, gateway), ping("1.1.1.1", "1.1.1.1", outside),
                      ping("8.8.8.8", "8.8.8.8", outside)],
        http_results=[nd.HttpResult("web", 204 if http else 0, 9.0, "OK" if http else "FAIL")],
        dns_results=[nd.DnsResult(n, "x", 9.0 if ok else -1.0, "", "OK" if ok else "FAIL", ip)
                     for (n, ip), ok in zip(names, dns)],
        trace_hops=[nd.TraceHop(i + 1, "*" if r < 0 else f"10.0.0.{i}", r) for i, r in enumerate(hops)],
        gateway_ip=GW, trace_target="8.8.8.8", download_mbps=50.0 if http else -1.0)


NO_DNS = (False, False, False, False)


def _categories(diag, **kw):
    return [f.category for f in correlate(diag_result=diag, **kw).findings]


def test_internet_down_is_not_called_a_dns_problem():
    """Router answers, nothing behind it does: the verdict was "DNS lookup failed on: …"."""
    r = correlate(diag_result=_diag(outside=False, http=False, dns=NO_DNS, hops=[2.0] + [-1.0] * 14))
    assert [f.category for f in r.findings] == ["External ISP Issue"]
    assert r.isp_issue_detected


def test_internet_down_is_seen_without_a_traceroute():
    assert _categories(_diag(outside=False, http=False, dns=NO_DNS)) == ["External ISP Issue"]


def test_router_down_is_the_router():
    r = correlate(diag_result=_diag(gateway=False, outside=False, http=False, dns=NO_DNS, hops=[-1.0] * 15))
    assert r.findings[0].category == "Local Network / Router Unreachable"
    assert not r.isp_issue_detected


def test_without_a_known_router_it_is_not_accused():
    d = _diag(outside=False, http=False, dns=NO_DNS)
    d.ping_results, d.gateway_ip = d.ping_results[1:], None
    [f] = correlate(diag_result=d).findings
    assert f.category == "Local Network / Router Unreachable"
    assert "no router was found" in f.headline


@pytest.mark.parametrize("hops", [
    [-1.0, 8.0, 9.0, 10.0],                         # the router does not answer traceroute
    [2.0, -1.0, -1.0, -1.0, -1.0, 12.0],            # the ISP's own routers do not either
    [2.0, 8.0] + [-1.0] * 13,                       # nor does the last stretch
])
def test_silent_hops_on_a_working_connection_are_no_fault(hops):
    assert _categories(_diag(hops=hops)) == []


def test_a_router_that_ignores_ping_is_not_down():
    assert _categories(_diag(gateway=False, hops=[-1.0, 8.0, 9.0])) == []


def test_only_your_own_dns_counts_as_a_dns_failure():
    """A network that blocks direct queries to 8.8.8.8 "could not resolve domain names"."""
    assert _categories(_diag(dns=(True, False, False, False))) == []
    assert _categories(_diag(dns=(False, True, True, True))) == ["DNS Resolution Failure"]
    assert _categories(_diag(dns=NO_DNS)) == ["DNS Resolution Failure"]


def test_the_summary_names_the_worst_finding():
    """"Local network hardware is working correctly" while a rogue bridge was found."""
    r = correlate(diag_result=_diag(outside=False, http=False, dns=NO_DNS, hops=[2.0] + [-1.0] * 14),
                  stp_bpdus=[SimpleNamespace(is_rogue=True, src_mac="aa:bb:cc:dd:ee:ff")])
    assert r.findings[0].category == "Rogue Network Bridge"
    assert "Rogue bridge" in r.plain_summary
    assert "working correctly" not in r.plain_summary


# ── Health Check ──────────────────────────────────────────────────────────────

TRACERT = """
Tracing route to 1.1.1.1 over a maximum of 8 hops

  1     4 ms     5 ms   133 ms  192.168.68.1
  2     *        9 ms     3 ms  100.114.42.137
  3     *        *        *     Request timed out.
  4    22 ms    14 ms     9 ms  1.1.1.1

Trace complete.
"""


def _canned(monkeypatch, output):
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=output, stderr="", returncode=0))


def test_health_check_traceroute_keeps_silent_hops(monkeypatch, fake_windows):
    _canned(monkeypatch, TRACERT)
    assert [(h.hop, h.ip, h.rtt_ms) for h in nd._traceroute("1.1.1.1", 8)] == [
        (1, "192.168.68.1", 4.0), (2, "100.114.42.137", 9.0), (3, "*", -1.0), (4, "1.1.1.1", 22.0)]


# ── Hop-by-Hop Trace ──────────────────────────────────────────────────────────

def _mtr(monkeypatch, output, cycles=1):
    from workers.scan_worker import MTRWorker
    _canned(monkeypatch, output)
    worker = MTRWorker("1.1.1.1", max_hops=8, interval_s=0)
    got = []
    worker.hop_result.connect(lambda h, ip, rtt: got.append((h, ip, rtt)))
    worker.cycle_done.connect(lambda c: c >= cycles and worker.stop())
    worker.run()
    return got


def test_hop_by_hop_counts_every_probe(monkeypatch, fake_windows):
    """Loss was 0 % on every hop: a probe without an answer was never reported."""
    got = _mtr(monkeypatch, TRACERT)
    lost = {h: (sum(r < 0 for n, _, r in got if n == h), sum(n == h for n, _, _ in got)) for h in (1, 2, 3, 4)}
    assert lost == {1: (0, 3), 2: (1, 3), 3: (3, 3), 4: (0, 3)}


def test_hop_by_hop_leaves_out_the_silent_tail(monkeypatch, fake_windows):
    silent = "".join(f"  {n}     *        *        *     Request timed out.\n" for n in range(2, 9))
    got = _mtr(monkeypatch, "  1     4 ms     5 ms     6 ms  192.168.68.1 \n" + silent)
    assert {h for h, _, _ in got} == {1, 2}


def _mtr_table(hop_results, cycle=1):
    from ui.tabs_diag_extra import _DiagExtraTabsMixin as Mixin
    from ui.tabs_helpers import _table
    host = SimpleNamespace(_mtr_stats={}, _mtr_cycle=0, _mtr_table=_table(
        ["Hop", "IP Address", "Sent", "Loss %", "Avg RTT (ms)", "Last RTT"]))
    for h, ip, rtt in hop_results:
        Mixin._on_mtr_hop(host, h, ip, rtt)
    Mixin._on_mtr_cycle(host, cycle)
    return host._mtr_table


def test_only_loss_that_reaches_the_end_is_coloured():
    from ui import styles as _s
    t = _mtr_table([(1, "a", 1.0), (2, "*", -1.0), (3, "c", 1.0), (4, "d", -1.0), (4, "d", 5.0)])
    colours = [t.item(r, 3).foreground().color().name().upper() for r in range(4)]
    assert t.item(1, 3).text() == "100%"
    assert colours[1] not in (_s.RED.upper(), _s.AMBER.upper())      # hop 3 lost nothing
    assert colours[3] == _s.RED.upper()                              # the target lost half


def test_a_hop_that_answers_later_gets_its_address():
    t = _mtr_table([(1, "*", -1.0), (1, "192.168.1.1", 2.0)])
    assert t.item(0, 1).text() == "192.168.1.1"


# ── ISP or router? ────────────────────────────────────────────────────────────

def _hop(key, ok):
    return HopResult(key, key, "x", ok, 5.0 if ok else None)


def test_working_internet_clears_the_router_and_the_isp():
    outside = [_hop(k, True) for k in ("google_dns", "cloudflare", "opendns")]
    assert _build_verdict([_hop("router", False), *outside])[0] == "all_ok"
    assert _build_verdict([_hop("router", True), _hop("isp_dns", False), *outside])[0] == "all_ok"


def test_gateway_is_read_not_guessed(monkeypatch):
    from modules import isp_vs_router_test as ivr
    monkeypatch.setattr(ivr, "get_network_info", lambda: {"gateway": "10.7.0.254"})
    assert ivr._detect_gateway() == "10.7.0.254"


# ── Service Diagnostics ───────────────────────────────────────────────────────

def _service(dns_ms=12.0, ipv4="1.2.3.4", ipv6="", tcp=True, status=200, avg=20.0, loss=0.0, sent=4):
    r = sd.ServiceDiagnosticResult(service_id="x", service_name="Steam")
    r.dns_probes = [probes.DnsProbeResult("x", ipv4=ipv4, ipv6=ipv6, rtt_ms=dns_ms)]
    r.tcp_probes = [probes.TcpProbeResult("x", 443, up=tcp, rtt_ms=31.0 if tcp else -1.0)]
    r.https_probes = [probes.HttpsProbeResult("https://x", up=0 < status < 500, status_code=status)]
    r.icmp_result = probes.IcmpProbeResult("x", avg_ms=avg, loss_pct=loss, sent=sent)
    return r


def _layer(r, ref=True):
    sd._classify(r, ref_reachable=ref)
    return r.failure_layer


def test_slow_dns_is_slow_not_failed():
    r = _service(dns_ms=900.0)
    assert _layer(r) == "dns"
    assert "failed" not in r.summary and "slow" in r.summary


def test_an_ipv6_only_name_resolves():
    assert _layer(_service(dns_ms=-1.0, ipv4="", ipv6="2606:4700::1")) == "none"


@pytest.mark.parametrize("gateway,layer", [(True, "local_network"), (False, "device")])
def test_no_internet_is_not_a_dns_setting(monkeypatch, gateway, layer):
    """The reference hosts are plain addresses: when they fail too, DNS is not the cause."""
    monkeypatch.setattr(sd, "_gateway_reachable", lambda: gateway)
    r = _service(dns_ms=-1.0, ipv4="", tcp=False, status=0, avg=-1.0, loss=100.0)
    assert _layer(r, ref=False) == layer
    assert "DNS settings" not in r.summary


def test_one_lost_ping_is_not_isp_congestion():
    assert _layer(_service(loss=25.0)) == "none"


@pytest.mark.parametrize("gateway_loss,reference_loss,layer", [
    (30.0, 30.0, "local_network"), (0.0, 30.0, "isp"), (0.0, 0.0, "routing"), (100.0, 0.0, "routing"),
])
def test_packet_loss_is_blamed_where_it_starts(monkeypatch, gateway_loss, reference_loss, layer):
    monkeypatch.setattr(sd, "_gateway_ip", lambda: GW)

    def ping(host, count=4):
        loss = gateway_loss if host == GW else reference_loss
        return probes.IcmpProbeResult(host, avg_ms=-1.0 if loss == 100 else 5.0, sent=count, loss_pct=loss)
    monkeypatch.setattr(sd, "icmp_probe", ping)
    assert _layer(_service(loss=50.0)) == layer


def test_a_host_under_one_millisecond_is_healthy():
    assert _layer(_service(avg=0.0)) == "none"
    r = _service(avg=0.0)
    sd._classify(r, True)
    assert r.latency.passed


def test_a_service_that_blocks_ping_is_healthy():
    r = _service(avg=-1.0, loss=100.0)
    assert _layer(r) == "none"
    assert r.latency.passed and "31 ms" in r.latency.detail
    assert "normally" in r.summary


def test_a_server_error_is_not_responding_normally():
    r = _service(status=503)
    _layer(r)
    assert "503" in r.summary and "normally" not in r.summary


def _trace(output, system="Windows", host="1.1.1.1"):
    r = probes.TracerouteResult(host=host)
    probes._parse_traceroute(output, r, system)
    return r


def test_service_trace_reaches_the_address_it_traced(monkeypatch):
    monkeypatch.setattr(probes.socket, "gethostbyname", lambda h: "5.6.7.8")    # round robin
    out = TRACERT.replace("to 1.1.1.1", "to www.x.com [1.1.1.1]")
    r = _trace(out, host="www.x.com")
    assert (r.reached, r.hop_count, r.anomalies) == (True, 4, [])


def test_a_repeated_address_is_not_a_loop_but_a_return_is():
    def row(n, ip):
        return f"  {n}     4 ms     5 ms     6 ms  {ip} \n"
    assert _trace(row(1, "10.0.0.1") + row(2, "10.0.0.1")).anomalies == []
    [loop] = _trace("".join(row(n, f"10.0.0.{1 + n % 2}") for n in range(1, 7))).anomalies
    assert "loop" in loop.lower()


def test_windows_trace_that_dies_early_is_reported():
    silent = "".join(f"  {n}     *        *        *     Request timed out.\n" for n in range(2, 6))
    [a] = _trace("  1     4 ms     5 ms     6 ms  192.168.68.1 \n" + silent).anomalies
    assert "terminated early" in a


def test_a_silent_end_is_fine_when_the_service_answers():
    r = _service()
    r.trace = probes.TracerouteResult("x", hop_count=9, anomalies=["Path terminated early — last 3 hops timed out"])
    r.trace.silent_tail = True
    sd._classify(r, True)
    assert r.path.passed


# ── DNS Benchmark ─────────────────────────────────────────────────────────────

def _dns_reply(rcode=0, answers=()):
    q = b"\x01x\x03com\x00" + struct.pack(">HH", 1, 1)
    body = b"".join(b"\xc0\x0c" + struct.pack(">HHIH", t, 1, 60, len(d)) + d for t, d in answers)
    return struct.pack(">HHHHHH", 0x1A2B, 0x8180 | rcode, 1, len(answers), 0, 0) + q + body


def _udp(monkeypatch, reply):
    class _Sock:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def settimeout(self, t): pass
        def sendto(self, *a): pass
        def recvfrom(self, n): return reply, ("9.9.9.9", 53)
    monkeypatch.setattr(nd.socket, "socket", lambda *a, **k: _Sock())


@pytest.mark.parametrize("rcode,works", [(0, True), (3, True), (2, False), (5, False)])
def test_a_resolver_that_refuses_is_not_the_fastest(monkeypatch, rcode, works):
    _udp(monkeypatch, _dns_reply(rcode))
    assert (nd._dns_latency("x.com", "9.9.9.9")[0] >= 0) is works


def test_the_address_behind_an_alias_is_shown(monkeypatch):
    _udp(monkeypatch, _dns_reply(answers=[(5, b"\x01y\xc0\x0e"), (1, bytes([1, 2, 3, 4]))]))
    assert nd._dns_latency("x.com", "9.9.9.9")[1] == "1.2.3.4"


def _benchmark(monkeypatch, latency, system_server="192.168.1.1"):
    from modules.probe_settings import DEFAULTS
    monkeypatch.setattr(nd, "load_probe_settings", lambda: DEFAULTS)
    monkeypatch.setattr(nd, "_system_dns_server", lambda: system_server)
    monkeypatch.setattr(nd, "_dns_latency", latency)
    return {r.server: r for r in nd.run_dns_benchmark()}


def test_system_dns_is_not_timed_from_this_pcs_cache(monkeypatch):
    rows = _benchmark(monkeypatch, lambda d, s: ({None: 0.1, "192.168.1.1": 24.0}.get(s, 12.0), "1.2.3.4"))
    assert rows["System DNS"].latency_ms == 24.0


def test_system_dns_that_works_is_never_failed(monkeypatch):
    rows = _benchmark(monkeypatch, lambda d, s: ((0.1 if s is None else -1.0), "1.2.3.4"))
    assert rows["System DNS"].status == "OK"
    assert rows["Google"].status == "FAIL"


def test_one_lost_dns_packet_is_not_a_failed_resolver(monkeypatch):
    replies = {"1.1.1.1": iter([-1.0, 10.0, 90.0, 11.0])}
    rows = _benchmark(monkeypatch, lambda d, s: (next(replies[s]) if s in replies else 5.0, "1.2.3.4"))
    assert (rows["Cloudflare"].status, rows["Cloudflare"].latency_ms) == ("OK", 11.0)


# ── Router or provider: the whole decision (session 27) ───────────────────────
# Turned around, almost every line of it went unnoticed by the tests above.

_ROUTER_FAULT, _ISP_FAULT = "Local Network / Router Unreachable", "External ISP Issue"


def _p(host, rtt, ip=""):
    from types import SimpleNamespace
    return SimpleNamespace(host=host, ip=ip, rtt_ms=rtt)


@pytest.mark.parametrize("hops, pings, http, expected", [
    # only a route test to go by: did it get to the end?
    ([2, 8, 9], [], [], None),
    ([2, -1, -1, -1], [], [], _ISP_FAULT),
    ([-1, -1, -1, -1], [], [], _ROUTER_FAULT),
    ([2, -1, -1, -1, 12], [], [], None),            # silent on the way, there in the end
    ([2, 8, 9, 10, -1], [], [], None),              # only the last one is silent
    ([2, 8, -1], [], [], _ISP_FAULT),               # half of the way is enough
    # pings decide over the route, and the router's own answer is not the internet's
    ([], [("Router", 2, "192.168.1.1"), ("DNS", -1, "8.8.8.8")], [], _ISP_FAULT),
    ([], [("Router", -1, "192.168.1.1"), ("DNS", -1, "8.8.8.8")], [], _ROUTER_FAULT),
    ([], [("Gateway", 2, ""), ("DNS", -1, "8.8.8.8")], [], _ISP_FAULT),
    ([], [("DNS", -1, "8.8.8.8"), ("DNS 2", 0, "1.1.1.1")], [], None),     # 0 ms is an answer
    ([2, -1, -1, -1], [("DNS", 9, "8.8.8.8")], [], None),
    ([], [("DNS", -1, "8.8.8.8")], ["OK"], None),
    ([2], [("DNS", -1, "8.8.8.8")], ["FAIL"], _ISP_FAULT),
])
def test_router_or_provider(hops, pings, http, expected):
    from types import SimpleNamespace
    from modules.root_cause_correlator import _correlate_isp
    found: list = []
    external = _correlate_isp(SimpleNamespace(
        trace_hops=[_p("", rtt) for rtt in hops], ping_results=[_p(*p) for p in pings],
        http_results=[SimpleNamespace(status=s) for s in http]), found, gateway_ip="192.168.1.1")
    assert [f.category for f in found] == ([expected] if expected else [])
    assert external is (expected == _ISP_FAULT)
