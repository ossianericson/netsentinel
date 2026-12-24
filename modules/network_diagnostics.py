"""
Module 6 — Network Health & Diagnostics

Runs connectivity and performance checks that help diagnose the most
common home-network problems without requiring admin privileges:

  • Ping latency to gateway, Cloudflare, Google DNS and public hostnames
  • DNS resolution speed against System / Cloudflare / Google / Quad9
  • DNS leak test (detects VPN/resolver exposure)
  • HTTP connectivity check (captive-portal detection)
  • Rough download-speed estimate (2 MB from Cloudflare edge)
  • Traceroute to 8.8.8.8 (first 15 hops)
"""

import json
import logging
import platform
import re
import socket
import struct
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from statistics import median
from typing import List, Optional, Tuple

from modules.diagnostic_card import _KNOWN_RESOLVERS
from modules.error_text import explain
from modules.https_trust import https_context
from modules.probe_settings import DEFAULTS, load_probe_settings
from modules.service_diagnostics_probes import first_a_record
from modules.traceroute_parse import parse_trace_rows
from modules.utils_net import get_network_info, icmp_ping, parallel_map

_log = logging.getLogger(__name__)


# ── Data classes ──────────────────────────────────────────────────────────────

@dataclass
class PingResult:
    host: str
    ip: str = ""
    rtt_ms: float = -1.0   # -1 = unreachable
    status: str = "UNKNOWN"  # OK / SLOW / FAIL


@dataclass
class DnsResult:
    server: str
    domain: str
    latency_ms: float = -1.0
    resolved_ip: str = ""
    status: str = "UNKNOWN"  # OK / SLOW / FAIL
    server_ip: str = ""      # the resolver's address; "" for System DNS


@dataclass
class HttpResult:
    url: str
    status_code: int = 0
    latency_ms: float = -1.0
    status: str = "UNKNOWN"  # OK / PARTIAL / FAIL


@dataclass
class TraceHop:
    hop: int
    ip: str
    rtt_ms: float = -1.0


@dataclass
class DnsLeakEntry:
    server_ip: str
    country: str = ""
    org: str = ""


@dataclass
class DnsLeakResult:
    """
    Result of a DNS leak test: which resolvers asked a leak-test service for unique
    names on this PC's behalf. ``not_testable`` means the check was switched off or
    could not run, so ``leak_detected = False`` says nothing.
    """
    resolvers_seen: List[DnsLeakEntry] = field(default_factory=list)
    leak_detected: bool = False
    plain_verdict: str = ""
    not_testable: bool = False


@dataclass
class DiagnosticsResult:
    ping_results: List[PingResult] = field(default_factory=list)
    dns_results: List[DnsResult] = field(default_factory=list)
    http_results: List[HttpResult] = field(default_factory=list)
    trace_hops: List[TraceHop] = field(default_factory=list)
    dns_leak: Optional[DnsLeakResult] = None
    download_mbps: float = -1.0
    public_ip: str = ""
    plain_verdict: str = ""
    gateway_ip: Optional[str] = None
    trace_target: str = ""   # where trace_hops lead (ping_hosts[0]); "" before v2.7.0


# ── Constants ─────────────────────────────────────────────────────────────────

_HTTP_TARGETS = [
    ("Google 204", DEFAULTS.logger_http_url),
    ("Cloudflare", DEFAULTS.extra_http_urls[0]),
    ("Apple captive", DEFAULTS.extra_http_urls[1]),
]

_DNS_SERVERS = [
    ("System DNS",  None),
    ("Cloudflare", DEFAULTS.dns_servers[0]),
    ("Google", DEFAULTS.dns_servers[1]),
    ("Quad9", DEFAULTS.dns_servers[2]),
]



# ── Internal helpers ──────────────────────────────────────────────────────────

def _ping_host(host: str, stop_event=None) -> Tuple[float, str]:
    """Return (avg_rtt_ms, resolved_ip).  rtt_ms = -1 on failure.

    Checks stop_event between each of the 3 pings so a mid-host cancellation
    doesn't have to wait out the full 3-ping sequence (~6s worst case).
    """
    try:
        resolved = socket.gethostbyname(host)
    except Exception:
        _log.debug("could not resolve %s; pinging it as given", host, exc_info=True)
        resolved = host
    rtts = []
    for _ in range(3):
        if stop_event is not None and stop_event.is_set():
            break
        rtts.append(icmp_ping(host, timeout=2.0))  # matches prior "ping -n/-c 3" behavior
    ok = [r for r in rtts if r >= 0]
    if ok:
        return sum(ok) / len(ok), resolved
    return -1.0, resolved


def _dns_latency(domain: str, server: Optional[str]) -> Tuple[float, str]:
    """Return (latency_ms, resolved_ip).  Uses raw UDP to a specific server."""
    if server is None:
        try:
            t0 = time.perf_counter()
            ip = socket.gethostbyname(domain)
            return (time.perf_counter() - t0) * 1000, ip
        except Exception:
            _log.debug("system DNS lookup of %s failed", domain, exc_info=True)
            return -1.0, ""
    # Minimal raw A-record query over UDP
    try:
        tid = 0x1A2B
        flags = 0x0100  # RD set
        query = struct.pack(">HHHHHH", tid, flags, 1, 0, 0, 0)
        for label in domain.rstrip(".").split("."):
            query += bytes([len(label)]) + label.encode()
        query += b"\x00"
        query += struct.pack(">HH", 1, 1)  # QTYPE A, QCLASS IN
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(2.5)
            t0 = time.perf_counter()
            s.sendto(query, (server, 53))
            data, _ = s.recvfrom(512)
            elapsed = (time.perf_counter() - t0) * 1000
        # An error reply is quick but useless. "No such name" (3) is still a real answer.
        if len(data) < 12 or data[3] & 0x0F not in (0, 3):
            return -1.0, ""
        return elapsed, first_a_record(data)
    except Exception:
        _log.debug("DNS query for %s to %s failed", domain, server, exc_info=True)
        return -1.0, ""


def _http_check(url: str) -> Tuple[int, float]:
    """Return (http_status_code, latency_ms)."""
    code, ms, _exc = _http_check_detail(url)
    return code, ms


def _http_check_detail(url: str) -> Tuple[int, float, Optional[BaseException]]:
    """Return (http_status_code, latency_ms, exception); the exception is set only when
    no HTTP answer came back, so a caller can say why (a certificate, not "No answer")."""
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "NetSentinel/2.0"}
        )
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=6, context=https_context()) as resp:
            resp.read(4096)
            return resp.status, (time.perf_counter() - t0) * 1000, None
    except urllib.error.HTTPError as exc:
        return exc.code, -1.0, None
    except Exception as exc:
        _log.debug("HTTP check of %s failed", url, exc_info=True)
        return 0, -1.0, exc


def _speed_test() -> float:
    """Return rough download speed in Mbps.  Returns -1 on failure."""
    url = load_probe_settings().download_url
    if not url:
        return -1.0
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "NetSentinel/2.0"}
        )
        t0 = time.monotonic()
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read(2_097_152)
        elapsed = time.monotonic() - t0
        if elapsed > 0:
            return (len(data) * 8) / (elapsed * 1_000_000)
    except Exception:
        _log.debug("speed test download failed", exc_info=True)  # non-fatal
    return -1.0


def _get_public_ip() -> str:
    """Return the public IP as seen from the internet."""
    for url in load_probe_settings().public_ip_urls:
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "NetSentinel/2.0"}
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                ip = resp.read(64).decode().strip()
                if re.match(r"^\d+\.\d+\.\d+\.\d+$", ip):
                    return ip
        except Exception:
            _log.debug("public IP lookup via %s failed", url, exc_info=True)
            continue
    return ""


def _traceroute(target: str = DEFAULTS.ping_hosts[0], max_hops: int = 15) -> List[TraceHop]:
    """Run traceroute/tracert and return every hop; one that stayed silent has rtt_ms -1."""
    system = platform.system()
    extra: dict = {"creationflags": subprocess.CREATE_NO_WINDOW} if system == "Windows" else {}
    hops: List[TraceHop] = []
    try:
        if system == "Windows":
            r = subprocess.run(
                ["tracert", "-d", "-h", str(max_hops), "-w", "1000", target],
                capture_output=True, text=True, timeout=90, **extra,
            )
        else:
            r = subprocess.run(
                ["traceroute", "-n", "-m", str(max_hops), "-w", "2", target],
                capture_output=True, text=True, timeout=90,
            )
        hops = [TraceHop(row.hop, row.ip, row.rtt_ms) for row in parse_trace_rows(r.stdout)]
    except Exception:
        pass  # non-fatal
    return hops


#: Lookups per leak test. One lookup reveals one resolver; a second operator only shows
#: up if the system spreads its queries, so ask several times.
_LEAK_LOOKUPS = 10


def _vpn_active() -> bool:
    from modules.network_environment import detect_environment
    return detect_environment().kind == "vpn"


def _judge_leak(result: DnsLeakResult) -> None:
    """Set ``leak_detected`` and the verdict from the resolvers seen.

    The service sees the VPN's public IP, so this PC's ISP is unknown. Only two operators
    that are not public resolvers count as a leak; one alone is named for the user to judge.
    """
    operators = sorted({e.org for e in result.resolvers_seen if e.org})
    names = ", ".join(operators) or "a resolver that does not name its operator"
    answered = f"Your DNS is answered by {names}."
    if not _vpn_active():
        result.plain_verdict = f"{answered} No VPN is active, so there is no tunnel to leak from."
        return
    private = [o for o in operators if not any(k in o.lower() for k in _KNOWN_RESOLVERS)]
    if len(private) > 1:
        result.leak_detected = True
        result.plain_verdict = (
            "⚠ Possible DNS leak: a VPN is active, but more than one company answers "
            f"your DNS queries: {', '.join(private)}."
        )
    else:
        result.plain_verdict = (
            f"{answered} A VPN is active: if that includes your internet provider, "
            "your DNS queries bypass the VPN."
        )


def _dns_leak_test() -> DnsLeakResult:
    """
    Ask a leak-test service (bash.ws by default) which resolvers handle this PC's DNS.
    1. Looks up unique subdomains, so the service sees the resolvers that ask for them.
    2. Fetches its list of those resolvers.

    Public resolvers answer from many addresses, so the verdict compares the companies
    that run the resolvers, never the number of addresses.
    """
    import uuid as _uuid
    result = DnsLeakResult()
    probes = load_probe_settings()
    if not probes.leak_base_url:
        result.not_testable = True
        result.plain_verdict = "DNS leak check disabled in Probe Targets."
        return result
    uid = _uuid.uuid4().hex[:12]
    url = probes.leak_base_url.rstrip("/") + "/" + uid + "?json"

    def _fetch() -> object:
        req = urllib.request.Request(url, headers={"User-Agent": "NetSentinel/2.0"})
        with urllib.request.urlopen(req, timeout=8) as r:
            return json.loads(r.read(65536).decode())

    def _lookup(n: int) -> None:
        try:
            socket.getaddrinfo(f"{n}.{uid}.{probes.leak_domain}", None)
        except OSError:
            pass  # non-fatal — only the query reaching the resolver matters

    try:
        _fetch()  # registers the test ID before the first lookup
        parallel_map(_lookup, range(1, _LEAK_LOOKUPS + 1), workers=_LEAK_LOOKUPS)
        entries = _fetch()
        seen_ips: set = set()
        # The reply also holds this PC's public IP ("ip") and a sentence ("conclusion").
        for e in entries if isinstance(entries, list) else []:
            ip = e.get("ip", "")
            if e.get("type", "dns") != "dns" or not ip or ip in seen_ips:
                continue
            seen_ips.add(ip)
            result.resolvers_seen.append(DnsLeakEntry(
                server_ip=ip,
                country=e.get("country_name", ""),
                org=e.get("org") or e.get("asn", ""),
            ))
        if result.resolvers_seen:
            _judge_leak(result)
        else:
            result.not_testable = True
            result.plain_verdict = (
                "Could not test for a DNS leak. The test service saw no DNS queries "
                "from this network."
            )
    except Exception as exc:
        _log.warning("DNS leak test failed: %r", exc)
        result.not_testable = True
        result.plain_verdict = f"Could not test for a DNS leak. {explain(exc).why}"

    return result


def _system_dns_server() -> str:
    """The resolver this PC is set to use, "" when unknown."""
    servers = get_network_info().get("dns_servers") or []
    return next((s for s in servers if re.fullmatch(r"\d+(?:\.\d+){3}", s)), "")


def _median_dns_latency(domain: str, server: Optional[str], stop_event=None) -> Tuple[float, str]:
    """Median of three answers. One lost packet is not a dead resolver: two are."""
    answers: List[Tuple[float, str]] = []
    misses = 0
    while len(answers) < 3 and misses < 2:
        if stop_event is not None and stop_event.is_set():
            break
        latency, resolved = _dns_latency(domain, server)
        if latency < 0:
            misses += 1
        else:
            answers.append((latency, resolved))
    if not answers:
        return -1.0, ""
    return median(ms for ms, _ in answers), next((ip for _, ip in answers if ip), "")


# ── Public API ────────────────────────────────────────────────────────────────

def run_dns_benchmark(domain: Optional[str] = None, stop_event=None) -> List[DnsResult]:
    """Compare DNS resolver latency: System / Cloudflare / Google / Quad9.

    Extracted from scan()'s DNS section (F-23) so the DNS & Stability page's
    "DNS Benchmark" tab can run just this check on demand, without the full
    ping/HTTP/traceroute/speed-test suite scan() performs.
    """
    results: List[DnsResult] = []
    probes = load_probe_settings()
    domain = domain or probes.dns_name
    servers = _DNS_SERVERS if probes.dns_servers == DEFAULTS.dns_servers else [
        ("System DNS", None), *((ip, ip) for ip in probes.dns_servers)
    ]
    for server_name, server_ip in servers:
        if stop_event is not None and stop_event.is_set():
            break
        latency, resolved = _median_dns_latency(domain, server_ip, stop_event)
        if server_ip is None and latency >= 0 and (own := _system_dns_server()):
            # Windows answers a repeated name from its own cache in ~0 ms, so ask the
            # resolver behind it the way the others are asked. If it only answers the
            # system (VPN, IPv6), the figure above stands: name lookups do work.
            direct, _ = _median_dns_latency(domain, own, stop_event)
            latency = direct if direct >= 0 else latency
        status = "FAIL" if latency < 0 else ("SLOW" if latency > 200 else "OK")
        results.append(
            DnsResult(
                server=server_name,
                domain=domain,
                latency_ms=latency,
                resolved_ip=resolved,
                status=status,
                server_ip=server_ip or "",
            )
        )
    return results


def scan(
    gateway_ip: Optional[str] = None,
    progress_cb=None,
    stop_event=None,
) -> DiagnosticsResult:
    """Run all diagnostics.  Returns a DiagnosticsResult."""

    def _cb(msg: str):
        if progress_cb:
            progress_cb(msg)

    def _stopped() -> bool:
        return stop_event is not None and stop_event.is_set()

    result = DiagnosticsResult(gateway_ip=gateway_ip)

    # 1. Ping tests
    _cb("Pinging gateway and public hosts…")
    targets = []
    if gateway_ip:
        targets.append(("Gateway", gateway_ip))
    probes = load_probe_settings()
    targets += [(host, host) for host in probes.diagnostic_ping_hosts]
    # Side by side, like the web checks below: each that gets no answer waits out its time limit,
    # and one after the other that was most of a run without internet.
    pings = parallel_map(lambda t: _ping_host(t[1], stop_event=stop_event), targets)
    for (name, _host), (rtt, resolved) in zip(targets, pings):
        status = "FAIL" if rtt < 0 else ("SLOW" if rtt > 100 else "OK")
        result.ping_results.append(
            PingResult(host=name, ip=resolved, rtt_ms=rtt, status=status)
        )

    # 2. DNS speed tests
    _cb("Testing DNS server latency…")
    result.dns_results = run_dns_benchmark(stop_event=stop_event)

    # 3. HTTP connectivity
    _cb("Checking internet connectivity…")
    http_targets = _HTTP_TARGETS if (
        probes.extra_http_urls == DEFAULTS.extra_http_urls
        and probes.logger_http_url == DEFAULTS.logger_http_url
        and probes.web_url == DEFAULTS.web_url
    ) else [(url, url) for url in (probes.web_url, probes.logger_http_url, *probes.extra_http_urls)]
    http_targets = list(dict.fromkeys(http_targets))
    checks = [] if _stopped() else parallel_map(lambda t: _http_check(t[1]), http_targets)
    for (name, _url), (code, latency) in zip(http_targets, checks):
        status = "OK" if code in (200, 204) else ("PARTIAL" if code > 0 else "FAIL")
        result.http_results.append(
            HttpResult(url=name, status_code=code, latency_ms=latency, status=status)
        )

    # Without internet the next steps cannot find anything, and each waits out its time limit:
    # "I can't connect at all" took two and a half minutes to say so.
    gateway_answers = any(p.host == "Gateway" and p.status != "FAIL" for p in result.ping_results)
    offline = bool(result.http_results) and all(h.status == "FAIL" for h in result.http_results) and all(
        p.status == "FAIL" for p in result.ping_results if p.host != "Gateway")
    if offline:
        result.dns_leak = DnsLeakResult(
            not_testable=True, plain_verdict="Not tested: there is no internet connection.")
        if not gateway_answers and not _stopped():
            # Some routers ignore ping; the first hop of a route shows whether this one is there.
            _cb("Looking for your router…")
            result.trace_target = probes.ping_hosts[0]
            result.trace_hops = _traceroute(probes.ping_hosts[0], max_hops=2)
            gateway_answers = any(h.rtt_ms >= 0 for h in result.trace_hops)
        result.plain_verdict = (
            "❌ No internet connection. Your router answers, but nothing beyond it does: check the "
            "lights and cables on your modem and router, then restart the modem."
            if gateway_answers else
            "❌ No internet connection, and your router does not answer: check that this device is "
            "on your Wi-Fi or cable, then restart the router."
        )
        return result

    # 4. Public IP
    _cb("Detecting public IP address…")
    if not _stopped():
        result.public_ip = _get_public_ip()

    # 5. Quick download check (~2 MB) — connectivity, not the line speed
    _cb("Quick download check…")
    if not _stopped():
        result.download_mbps = _speed_test()

    # 6. Traceroute (quick, first 15 hops to 8.8.8.8)
    _cb(f"Running traceroute to {probes.ping_hosts[0]}…")
    result.trace_target = probes.ping_hosts[0]
    if not _stopped():
        result.trace_hops = _traceroute(probes.ping_hosts[0], max_hops=15)

    # 7. DNS leak test
    _cb("Running DNS leak test…")
    if not _stopped():
        result.dns_leak = _dns_leak_test()

    # 8. Plain-English verdict
    fail_pings = [p for p in result.ping_results if p.status == "FAIL"]
    if result.http_results and all(h.status == "FAIL" for h in result.http_results):
        own_dns = next((d for d in result.dns_results if d.server == "System DNS"), None)
        result.plain_verdict = (
            "❌ The internet answers, but no web page opens: your DNS server, which turns names into "
            "addresses, does not answer. Restart the router, or choose another DNS server."
            if own_dns is not None and own_dns.status == "FAIL" else
            "❌ The internet answers, but no web page opens. A firewall, a proxy or a sign-in page "
            "can be in the way."
        )
    elif fail_pings and any(h.status == "OK" for h in result.http_results):
        names = ", ".join(p.host for p in fail_pings)
        result.plain_verdict = (
            f"✅ Internet working. {names} did not answer ping, which some routers and "
            "networks block; on its own that is not a fault."
        )
    elif fail_pings:
        names = ", ".join(p.host for p in fail_pings)
        result.plain_verdict = (
            f"⚠ Some hosts unreachable ({names}). "
            "Partial connectivity — possible DNS or routing issue."
        )
    elif result.download_mbps > 0:
        speed_str = (
            f"{result.download_mbps:.0f} Mbps"
            if result.download_mbps >= 1
            else f"{result.download_mbps * 1000:.0f} Kbps"
        )
        sys_dns = next(
            (d for d in result.dns_results if d.server == "System DNS"), None
        )
        dns_str = (
            f"  System DNS: {sys_dns.latency_ms:.0f} ms."
            if sys_dns and sys_dns.latency_ms > 0
            else ""
        )
        result.plain_verdict = (
            # One 2 MB download (~60 Mbps on a ~490 Mbps line): a connectivity check, not
            # the line's speed — Network Grade and the ISP report use a Speed Test.
            f"✅ Internet working.  Quick 2 MB download check ≈ {speed_str} "
            f"(run a Speed Test for your line's full speed).{dns_str}"
        )
    else:
        result.plain_verdict = (
            "✅ Connectivity OK. Quick download check unavailable (may be blocked by firewall)."
        )

    return result
