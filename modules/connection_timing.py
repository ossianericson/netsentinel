"""Connection setup timing — where a new HTTPS connection spends its time.

Measures one connection the way ``curl -w`` reports it, as cumulative times
from the start of the request:

  namelookup     DNS answer received            (curl time_namelookup)
  connect        TCP handshake done             (curl time_connect)
  appconnect     TLS handshake done             (curl time_appconnect)
  starttransfer  first byte of the HTTP answer  (curl time_starttransfer)

The gaps between them name the slow layer (``classify``):

  DNS → TCP ≥ ~1 s      the first SYN was lost and retransmitted. Windows and
                        Linux retry after 1 s, then 2, 4, 8 s, so outliers near
                        1, 3, 7 or 15 s mean 1, 2, 3 or 4 lost SYNs.
  DNS itself slow       a DNS problem.
  TCP → TLS jump        packets lost during the TLS handshake.
  TLS fails at once     something refused it: a certificate, a proxy, the clock.
  TLS → first byte jump the server was slow to answer.

Sampled every few rounds by the connection watch (modules/layer_watch.py).
IPv4 only, so an IPv6 fallback delay (modules/ipv6_health.py) cannot be
mistaken for a lost SYN.

Pure Python — no PyQt imports.
"""
from __future__ import annotations

import logging
import socket
import ssl
import time
from dataclasses import dataclass
from typing import Callable, List, Optional

from modules.https_trust import https_context

log = logging.getLogger(__name__)

__all__ = [
    "SetupTiming", "measure", "classify", "lost_syns", "format_timing",
    "ISSUE_DNS", "ISSUE_SYN", "ISSUE_TLS", "ISSUE_REFUSED", "ISSUE_SERVER", "fmt_ms",
]

ISSUE_DNS    = "dns"      # slow or failed name lookup
ISSUE_SYN    = "syn"      # TCP SYN lost (connect ≥ ~1 s) or connect failed
ISSUE_TLS    = "tls"      # packets lost during the TLS handshake
ISSUE_REFUSED = "refused" # the TLS handshake was turned down at once: no packet was lost
ISSUE_SERVER = "server"   # TLS done, server slow to send the first byte

DNS_SLOW_MS = 800.0
SYN_LOST_MS = 900.0                       # first SYN retransmit fires at ~1 s
# Cumulative time of the n-th SYN retransmit (1, 2, 4, 8 s back-off), minus
# a margin for the RTT and timer slack.
_SYN_STEPS_MS = (900.0, 2900.0, 6900.0, 14900.0)
TLS_LOSS_MS = 900.0
SERVER_SLOW_MS = 1500.0
# A phase counts as a "jump" only when it is also many round trips long, so a
# high-latency link (satellite, congested mobile) is not misread as loss.
_TLS_RTTS = 4
_SERVER_RTTS = 6

CONNECT_TIMEOUT_S = 16.0                  # long enough to see 4 lost SYNs
IO_TIMEOUT_S = 8.0


@dataclass
class SetupTiming:
    """One timed connection. Times are ms from the start; -1 = stage not reached."""
    ts: float
    host: str
    namelookup_ms: float
    connect_ms: float
    appconnect_ms: float
    starttransfer_ms: float
    failed_stage: str = ""     # "" | "dns" | "tcp" | "tls" | "http"
    failed_ms: float = -1.0    # when it failed; -1 = it did not
    address: str = ""

    @staticmethod
    def _gap(later: float, earlier: float) -> Optional[float]:
        if later < 0 or earlier < 0:
            return None
        return later - earlier

    @property
    def dns_phase(self) -> Optional[float]:
        return self.namelookup_ms if self.namelookup_ms >= 0 else None

    @property
    def tcp_phase(self) -> Optional[float]:
        return self._gap(self.connect_ms, self.namelookup_ms)

    @property
    def tls_phase(self) -> Optional[float]:
        return self._gap(self.appconnect_ms, self.connect_ms)

    @property
    def ttfb_phase(self) -> Optional[float]:
        return self._gap(self.starttransfer_ms, self.appconnect_ms)


def lost_syns(tcp_phase_ms: float) -> int:
    """Number of SYNs lost before a connect that took ``tcp_phase_ms``."""
    return sum(1 for step in _SYN_STEPS_MS if tcp_phase_ms >= step)


def classify(t: SetupTiming) -> List[str]:
    """Layers that were slow or failed for this connection, in setup order."""
    issues: List[str] = []
    if t.failed_stage == "dns" or (t.dns_phase is not None and t.dns_phase >= DNS_SLOW_MS):
        issues.append(ISSUE_DNS)
    if t.failed_stage == "dns":
        return issues
    tcp = t.tcp_phase
    if t.failed_stage == "tcp" or (tcp is not None and tcp >= SYN_LOST_MS):
        issues.append(ISSUE_SYN)
    if t.failed_stage == "tcp":
        return issues
    # RTT estimate for the "many round trips" test: the connect time, unless
    # that connect itself was stretched by a lost SYN.
    rtt = tcp if (tcp is not None and tcp < SYN_LOST_MS) else 0.0
    tls = t.tls_phase
    if t.failed_stage == "tls" and 0 <= t.failed_ms - t.connect_ms < TLS_LOSS_MS:
        issues.append(ISSUE_REFUSED)
    elif t.failed_stage == "tls" or (tls is not None and tls >= max(TLS_LOSS_MS, _TLS_RTTS * rtt)):
        issues.append(ISSUE_TLS)
    ttfb = t.ttfb_phase
    if t.failed_stage == "http" or (
            ttfb is not None and ttfb >= max(SERVER_SLOW_MS, _SERVER_RTTS * rtt)):
        issues.append(ISSUE_SERVER)
    return issues


def fmt_ms(ms: float) -> str:
    """'1.1 s' from 1 s up, '35 ms' from 10 ms, one decimal below (a cached lookup is ~0.3 ms)."""
    if ms >= 1000:
        return f"{ms / 1000:.1f} s"
    return f"{ms:.1f} ms" if ms < 10 else f"{ms:.0f} ms"


def format_timing(t: SetupTiming) -> str:
    """'DNS 12 ms → TCP 35 ms → TLS 80 ms → first byte 140 ms' (phase durations)."""
    stages = (("DNS", "dns", t.dns_phase), ("TCP", "tcp", t.tcp_phase),
              ("TLS", "tls", t.tls_phase), ("first byte", "http", t.ttfb_phase))
    parts: List[str] = []
    for label, stage, phase in stages:
        if t.failed_stage == stage:
            parts.append(f"{label} failed")
            break
        if phase is None:
            break
        parts.append(f"{label} {fmt_ms(phase)}")
    return " → ".join(parts)


# ── Real stages (each injectable for tests) ──────────────────────────────────

def _resolve(host: str, port: int) -> str:
    return str(socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)[0][4][0])


def _connect(addr: str, port: int, timeout: float) -> socket.socket:
    return socket.create_connection((addr, port), timeout=timeout)


def _make_handshake(verify: bool) -> Callable[[socket.socket, str, float], ssl.SSLSocket]:
    if verify:
        ctx = https_context()
    else:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    def _handshake(sock: socket.socket, host: str, timeout: float) -> ssl.SSLSocket:
        sock.settimeout(timeout)
        return ctx.wrap_socket(sock, server_hostname=host)
    return _handshake


def _first_byte(sock: socket.socket, host: str, path: str, timeout: float) -> None:
    sock.settimeout(timeout)
    sock.sendall((f"HEAD {path} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: NetSentinel\r\n"
                  "Connection: close\r\n\r\n").encode("ascii"))
    if not sock.recv(1):
        raise ConnectionError("connection closed before the first byte")


def _close(sock: object) -> None:
    try:
        sock.close()  # type: ignore[attr-defined]
    except OSError:
        log.debug("connection_timing: close failed", exc_info=True)


def measure(
    host: str,
    port: int = 443,
    path: str = "/",
    timeout: float = IO_TIMEOUT_S,
    *,
    verify: bool = True,
    connect_timeout: float = CONNECT_TIMEOUT_S,
    clock: Callable[[], float] = time.perf_counter,
    resolve: Optional[Callable[[str, int], str]] = None,
    connect: Optional[Callable[[str, int, float], socket.socket]] = None,
    handshake: Optional[Callable] = None,
    first_byte: Optional[Callable] = None,
    close: Callable[[object], None] = _close,
) -> SetupTiming:
    """Time one HTTPS request to ``host``: DNS → TCP → TLS → first byte."""
    resolve = resolve or _resolve
    connect = connect or _connect
    handshake = handshake or _make_handshake(verify)
    first_byte = first_byte or _first_byte
    ts = time.time()
    times = [-1.0, -1.0, -1.0, -1.0]
    address = ""
    sock: Optional[socket.socket] = None
    stage = "dns"
    failed_ms = -1.0
    t0 = clock()
    try:
        address = resolve(host, port)
        times[0] = (clock() - t0) * 1000.0
        stage = "tcp"
        sock = connect(address, port, connect_timeout)
        times[1] = (clock() - t0) * 1000.0
        stage = "tls"
        sock = handshake(sock, host, timeout) or sock
        times[2] = (clock() - t0) * 1000.0
        stage = "http"
        first_byte(sock, host, path, timeout)
        times[3] = (clock() - t0) * 1000.0
        stage = ""
    except Exception:
        # The stage that raised, and how soon, is the answer (lost SYNs, a refusal, a timeout…).
        failed_ms = (clock() - t0) * 1000.0
        log.debug("connection_timing: %s failed at %s", host, stage, exc_info=True)
    finally:
        if sock is not None:
            close(sock)
    return SetupTiming(ts=ts, host=host, namelookup_ms=times[0], connect_ms=times[1],
                       appconnect_ms=times[2], starttransfer_ms=times[3],
                       failed_stage=stage, failed_ms=failed_ms, address=address)
