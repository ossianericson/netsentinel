"""
Service Diagnostics Probes — low-level network probes used by DiagnosticEngine.

Each probe runs one measurement and returns a structured result.
Pure Python — no admin privileges required, no PyQt6 imports.

Not a name_resolver duplicate: dns_probe here performs *forward* DNS
resolution (hostname -> IP) as a service-health check, distinct from
name_resolver's reverse-DNS/NetBIOS/mDNS best-effort device naming.
"""
from __future__ import annotations

import platform
import re
import socket
import struct
import subprocess
import time
from dataclasses import dataclass, field
from typing import List, Optional

from modules.traceroute_parse import parse_trace_rows, trace_destination
from modules.utils_net import reply_rtts as _reply_rtts
from modules.utils_net import tcp_probe as _shared_tcp_probe
from modules.error_text import reason as _reason


# ── DNS probe ─────────────────────────────────────────────────────────────────

@dataclass
class DnsProbeResult:
    hostname: str
    ipv4: str = ""       # empty = unresolved
    ipv6: str = ""
    rtt_ms: float = -1.0  # -1 = failed
    error: str = ""


def dns_probe(hostname: str, server: Optional[str] = None) -> DnsProbeResult:
    """Resolve hostname, measuring round-trip time. Optionally query a specific DNS server."""
    result = DnsProbeResult(hostname=hostname)
    t0 = time.monotonic()
    try:
        if server:
            result.ipv4 = _raw_dns_a(hostname, server)
        else:
            result.ipv4 = socket.gethostbyname(hostname)
        result.rtt_ms = (time.monotonic() - t0) * 1000
    except Exception as exc:
        result.error = _reason(exc)
        result.rtt_ms = -1.0

    # IPv6 best-effort via system resolver
    try:
        infos = socket.getaddrinfo(hostname, None, socket.AF_INET6)
        if infos:
            result.ipv6 = str(infos[0][4][0])
    except Exception:
        pass  # no AAAA record or IPv6 not available — non-fatal

    return result


def _raw_dns_a(domain: str, server: str) -> str:
    """Send a minimal A-record DNS query directly to server. Returns resolved IPv4 or raises."""
    tid = 0x1A2B
    flags = 0x0100  # RD bit set
    query = struct.pack(">HHHHHH", tid, flags, 1, 0, 0, 0)
    for label in domain.rstrip(".").split("."):
        query += bytes([len(label)]) + label.encode()
    query += b"\x00"
    query += struct.pack(">HH", 1, 1)  # QTYPE A, QCLASS IN
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(2.5)
        s.sendto(query, (server, 53))
        data, _ = s.recvfrom(512)
    address = first_a_record(data)
    if not address:
        raise OSError("No A record in DNS response")
    return address


def _skip_name(data: bytes, pos: int) -> int:
    while pos < len(data) and data[pos]:
        if data[pos] & 0xC0 == 0xC0:      # compression pointer: two bytes, ends the name
            return pos + 2
        pos += data[pos] + 1
    return pos + 1


def first_a_record(data: bytes) -> str:
    """The first IPv4 address in a DNS reply, past any CNAMEs; "" when it has none."""
    try:
        pos = _skip_name(data, 12) + 4
        for _ in range(struct.unpack(">H", data[6:8])[0]):
            pos = _skip_name(data, pos)
            rtype, _cls, _ttl, length = struct.unpack(">HHIH", data[pos:pos + 10])
            pos += 10
            if rtype == 1 and length == 4 and len(data) >= pos + 4:
                return ".".join(str(b) for b in data[pos:pos + 4])
            pos += length
    except struct.error:
        pass  # truncated reply — no address in it
    return ""


# ── TCP probe ─────────────────────────────────────────────────────────────────

@dataclass
class TcpProbeResult:
    host: str
    port: int
    up: bool = False
    rtt_ms: float = -1.0
    error: str = ""


def tcp_probe(host: str, port: int, timeout: float = 5.0) -> TcpProbeResult:
    """Attempt a TCP connection and measure connect latency."""
    result = TcpProbeResult(host=host, port=port)
    result.up, rtt, result.error = _shared_tcp_probe(host, port, timeout)
    if result.up:
        result.rtt_ms = rtt
    return result


# ── HTTPS probe ───────────────────────────────────────────────────────────────

@dataclass
class HttpsProbeResult:
    url: str
    up: bool = False
    status_code: int = 0
    rtt_ms: float = -1.0
    error: str = ""


def https_probe(url: str, timeout: float = 8.0) -> HttpsProbeResult:
    """Make an HTTPS GET request and measure response time."""
    import urllib.error
    import urllib.request
    result = HttpsProbeResult(url=url)
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "NetSentinel/2.0 (connectivity-check)"},
        )
        t0 = time.monotonic()
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read(512)
            result.rtt_ms = (time.monotonic() - t0) * 1000
            result.status_code = resp.status
        result.up = True
    except Exception as exc:
        import urllib.error as _ue
        if isinstance(exc, _ue.HTTPError):
            result.status_code = exc.code
            result.up = exc.code < 500  # 4xx = reachable; 5xx = server error
            result.error = f"HTTP {exc.code}"
        else:
            result.error = _reason(exc)
    return result


# ── ICMP probe (ping statistics) ──────────────────────────────────────────────

@dataclass
class IcmpProbeResult:
    host: str
    min_ms: float = -1.0
    avg_ms: float = -1.0
    max_ms: float = -1.0
    loss_pct: float = 100.0
    jitter_ms: float = -1.0
    error: str = ""
    sent: int = 0          # pings behind loss_pct; 0 = unknown


def icmp_probe(host: str, count: int = 4) -> IcmpProbeResult:
    """Run a ping and return latency statistics."""
    result = IcmpProbeResult(host=host, sent=count)
    system = platform.system()
    extra: dict = (
        {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if system == "Windows" else {}
    )
    try:
        if system == "Windows":
            cmd = ["ping", "-n", str(count), "-w", "2000", host]
        else:
            cmd = ["ping", "-c", str(count), "-W", "2", host]
        r = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=count * 3 + 5,
            **extra,
        )
        _parse_ping_output(r.stdout, result, system)
    except Exception as exc:
        result.error = _reason(exc)
    return result


def _parse_ping_output(output: str, result: IcmpProbeResult, system: str) -> None:
    if system == "Windows":
        m = re.search(
            r"Minimum\s*=\s*(\d+)ms.*?Maximum\s*=\s*(\d+)ms.*?Average\s*=\s*(\d+)ms",
            output,
            re.DOTALL,
        )
        if m:
            result.min_ms = float(m.group(1))
            result.max_ms = float(m.group(2))
            result.avg_ms = float(m.group(3))
            result.jitter_ms = result.max_ms - result.min_ms
        else:
            # The summary labels above are translated on every non-English Windows
            # ("Kortast/Langst/Medel", "Minimo/Maximo/Media"). Derive the same
            # figures from the reply lines instead: "TTL=", "ms" and the "="/"<"
            # separator are untranslated, so this works on every locale.
            rtts = _reply_rtts(output)
            if rtts:
                result.min_ms = min(rtts)
                result.max_ms = max(rtts)
                result.avg_ms = sum(rtts) / len(rtts)
                result.jitter_ms = result.max_ms - result.min_ms
        # "(N% loss)" is "(N% forlust)" / "(N% perdidos)" elsewhere, but the
        # parenthesised percentage itself is untranslated and occurs exactly once.
        loss_m = re.search(r"\((\d+(?:\.\d+)?)\s*%", output)
        if loss_m:
            result.loss_pct = float(loss_m.group(1))
        elif result.avg_ms >= 0:
            result.loss_pct = 0.0
    else:
        m = re.search(
            r"min/avg/max(?:/mdev)?\s*=\s*([\d.]+)/([\d.]+)/([\d.]+)(?:/([\d.]+))?",
            output,
        )
        if m:
            result.min_ms = float(m.group(1))
            result.avg_ms = float(m.group(2))
            result.max_ms = float(m.group(3))
            result.jitter_ms = (
                float(m.group(4)) if m.group(4) else result.max_ms - result.min_ms
            )
        loss_m = re.search(r"(\d+(?:\.\d+)?)%\s+packet\s+loss", output)
        if loss_m:
            result.loss_pct = float(loss_m.group(1))
        elif result.avg_ms >= 0:
            result.loss_pct = 0.0


# ── Traceroute probe ──────────────────────────────────────────────────────────

@dataclass
class TraceHop:
    hop: int
    ip: str
    rtt_ms: float = -1.0


@dataclass
class TracerouteResult:
    host: str
    hops: List[TraceHop] = field(default_factory=list)
    hop_count: int = 0
    reached: bool = False
    anomalies: List[str] = field(default_factory=list)
    silent_tail: bool = False   # the last hops did not answer


def traceroute_probe(host: str, max_hops: int = 15) -> TracerouteResult:
    """Run a traceroute and detect routing anomalies."""
    result = TracerouteResult(host=host)
    system = platform.system()
    extra: dict = (
        {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if system == "Windows" else {}
    )
    try:
        if system == "Windows":
            cmd = ["tracert", "-d", "-w", "1000", "-h", str(max_hops), host]
        else:
            cmd = ["traceroute", "-n", "-w", "2", "-m", str(max_hops), host]
        r = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=max_hops * 5 + 10,
            **extra,
        )
        _parse_traceroute(r.stdout, result, system)
    except Exception as exc:
        result.anomalies.append(f"Traceroute failed: {exc}")
    return result


def _parse_traceroute(output: str, result: TracerouteResult, system: str) -> None:
    rows = parse_trace_rows(output)
    result.hops = [TraceHop(hop=r.hop, ip=r.ip, rtt_ms=r.rtt_ms) for r in rows]
    result.hop_count = len(rows)

    # A loop comes back to an address after visiting another one. The same address twice
    # in a row is normal: NAT, or a target that answers one hop early.
    last_seen: dict = {}
    for i, row in enumerate(rows):
        if row.ip == "*":
            continue
        if row.ip in last_seen and any(r.ip not in ("*", row.ip) for r in rows[last_seen[row.ip]:i]):
            result.anomalies.append(f"Routing loop detected at hop {row.hop} ({row.ip})")
            break
        last_seen[row.ip] = i

    if rows and rows[-1].ip != "*":
        # The header names the address traced; looking the name up again can give another
        # one of the service's addresses.
        target = trace_destination(output)
        if not target:
            try:
                target = socket.gethostbyname(result.host)
            except OSError:
                pass  # can't confirm — non-fatal
        result.reached = rows[-1].ip == target

    silent = next((i for i, r in enumerate(reversed(rows)) if r.ip != "*"), len(rows))
    if silent >= 3:
        result.silent_tail = True
        result.anomalies.append(f"Path terminated early — last {silent} hops timed out")
