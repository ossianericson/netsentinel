"""IPv6 checks for What's Wrong? — fallback delay, half-working IPv6, stale gateway.

When the system prefers IPv6 and IPv6 does not get through, each new
connection first tries IPv6, gives up after the Happy Eyeballs delay (~250 ms
in browsers and curl) and only then connects over IPv4. Ping, DNS and speed
tests look fine; pages feel sluggish because every one of their 50–100
connections pays the delay.

``measure_fallback`` times a connect in the system's own address order
(``getaddrinfo`` with no family filter, each non-final attempt given the
Happy Eyeballs delay before the next address is tried) against a forced
IPv4 connect. On the reference line the system order took 0.23 s and IPv4
0.02 s.

Health checks (``check``):
  half-working IPv6  the client has a global IPv6 address (2000::/3, e.g. 2a02:…)
                     but a ping to 2606:4700:4700::1111 fails.
  stale IPv6 gateway an IPv6 default route (fe80::…) remains while the client has
                     no global IPv6 address — typically left behind after IPv6
                     was turned off in the router.
The default route is read from ``route print -6`` by row structure, never by
its translated labels (RULE-WIN23).

Pure Python — no PyQt imports. Called from workers/diagnosis_worker.py.
"""
from __future__ import annotations

import ipaddress
import logging
import platform
import re
import socket
import statistics
import subprocess
import time
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

from modules.probe_settings import DEFAULTS, load_probe_settings
from modules.root_cause_types import LOW, MEDIUM, CorrelatedFinding
from modules.utils_net import icmp_ping, tcp_probe
from nethelper import netlink

log = logging.getLogger(__name__)

__all__ = ["FallbackResult", "Ipv6Check", "measure_fallback", "check", "ipv6_findings",
           "global_ipv6_addresses", "ipv6_default_gateways",
           "CAT_IPV6_FALLBACK", "CAT_IPV6_HALF", "CAT_IPV6_STALE_GW", "IPV6_CATEGORIES"]

CAT_IPV6_FALLBACK = "Every Connection Waits for IPv6 First"
CAT_IPV6_HALF     = "IPv6 Half-Working"
CAT_IPV6_STALE_GW = "Leftover IPv6 Gateway"
IPV6_CATEGORIES = frozenset({CAT_IPV6_FALLBACK, CAT_IPV6_HALF, CAT_IPV6_STALE_GW})

PING6_TARGET = DEFAULTS.ipv6_ping_host
PING6_TIMEOUT_S = 2.0
_GLOBAL_UNICAST = ipaddress.IPv6Network("2000::/3")

ATTEMPT_DELAY_S = 0.25        # Happy Eyeballs connection-attempt delay (RFC 8305 default)
CONNECT_TIMEOUT_S = 3.0
TRIALS = 3
PENALTY_MIN_MS = 150.0        # below this the fallback is not worth a finding



@dataclass
class FallbackResult:
    host: str
    first_family: Optional[str]      # "ipv6" | "ipv4" | None (name did not resolve)
    system_ms: float                 # connect in the system's address order; -1 = failed
    ipv4_ms: float                   # forced IPv4; -1 = failed or no IPv4 address
    ipv6_ms: Optional[float]         # forced IPv6; None = no IPv6 address offered, -1 = failed

    @property
    def penalty_ms(self) -> Optional[float]:
        """Extra time the system's choice costs over going straight to IPv4."""
        if self.first_family is None or self.system_ms < 0 or self.ipv4_ms < 0:
            return None
        return max(self.system_ms - self.ipv4_ms, 0.0)


@dataclass
class Ipv6Check:
    """Everything What's Wrong? learned about IPv6 in one run."""
    fallback: Optional[FallbackResult] = None
    global_addresses: List[str] = field(default_factory=list)
    default_gateways: List[str] = field(default_factory=list)
    ping6_target: str = PING6_TARGET
    ping6_ok: Optional[bool] = None      # None = not tried (no global address)


def _family_name(family: int) -> str:
    return "ipv6" if family == socket.AF_INET6 else "ipv4"


def _connect(addr: str, family: int, timeout: float) -> Tuple[bool, float]:
    """(connected, ms spent) — a failed attempt still costs time, which is the point.

    ``addr`` is a literal of ``family``, so tcp_probe connects over that family.
    """
    t0 = time.perf_counter()
    ok, _ms, _err = tcp_probe(addr, 443, timeout=timeout)
    return ok, (time.perf_counter() - t0) * 1000.0


def _median(values: List[float]) -> float:
    ok = [v for v in values if v >= 0]
    # A probe that failed in most trials counts as failed.
    if not ok or (len(values) > 1 and len(ok) * 2 <= len(values)):
        return -1.0
    return float(statistics.median(ok))


def measure_fallback(
    host: Optional[str] = None,
    *,
    resolve: Callable = socket.getaddrinfo,
    connect: Callable = _connect,
    trials: int = TRIALS,
    attempt_delay_s: float = ATTEMPT_DELAY_S,
    timeout: float = CONNECT_TIMEOUT_S,
) -> FallbackResult:
    """Connect time in the system's address order vs forced IPv4 (and IPv6)."""
    host = host or load_probe_settings().ipv6_fallback_host
    try:
        order = [(ai[0], ai[4][0]) for ai in resolve(host, 443, socket.AF_UNSPEC,
                                                      socket.SOCK_STREAM)]
    except OSError:
        log.debug("ipv6_health: %s did not resolve", host, exc_info=True)
        order = []
    if not order:
        return FallbackResult(host, None, -1.0, -1.0, None)

    def _first_of(family: int) -> Optional[str]:
        try:
            infos = resolve(host, 443, family, socket.SOCK_STREAM)
        except OSError:
            return None
        return str(infos[0][4][0]) if infos else None

    v4_addr = _first_of(socket.AF_INET)
    v6_addr = next((a for f, a in order if f == socket.AF_INET6), None)

    def _system_once() -> float:
        spent = 0.0
        for i, (family, addr) in enumerate(order):
            last = i == len(order) - 1
            ok, ms = connect(addr, family, timeout if last else attempt_delay_s)
            spent += ms
            if ok:
                return spent
        return -1.0

    system = [_system_once() for _ in range(trials)]
    v4 = [connect(v4_addr, socket.AF_INET, timeout) for _ in range(trials)] if v4_addr else []
    v6 = [connect(v6_addr, socket.AF_INET6, timeout) for _ in range(trials)] if v6_addr else []
    return FallbackResult(
        host=host,
        first_family=_family_name(order[0][0]),
        system_ms=_median(system),
        ipv4_ms=_median([ms if ok else -1.0 for ok, ms in v4]) if v4 else -1.0,
        ipv6_ms=_median([ms if ok else -1.0 for ok, ms in v6]) if v6 else None,
    )


# ── Health: addresses, default route, IPv6 reachability ──────────────────────

def global_ipv6_addresses(if_addrs: Optional[Callable] = None,
                          if_stats: Optional[Callable] = None) -> List[str]:
    """Global-unicast IPv6 addresses (2000::/3) on interfaces that are up."""
    import psutil
    addrs = (if_addrs or psutil.net_if_addrs)()
    stats = (if_stats or psutil.net_if_stats)()
    out: List[str] = []
    for name, entries in addrs.items():
        st = stats.get(name)
        if st is not None and not st.isup:
            continue
        for a in entries:
            if a.family != socket.AF_INET6:
                continue
            raw = a.address.split("%", 1)[0]
            try:
                ip = ipaddress.IPv6Address(raw)
            except ValueError:
                continue
            if ip in _GLOBAL_UNICAST and raw not in out:
                out.append(raw)
    return out


# `route print -6` row:  "<If> <Metric> ::/0 <gateway>" — numbers and the
# prefix are untranslated on every locale; the header labels are not.
_WIN_DEFAULT_RE = re.compile(r"^\s*\d+\s+\d+\s+::/0\s+(\S+)", re.MULTILINE)
_LINUX_DEFAULT_RE = re.compile(r"^default\s+via\s+(\S+)", re.MULTILINE)
_MAC_DEFAULT_RE = re.compile(r"^default\s+(\S+)", re.MULTILINE)


def ipv6_default_gateways(run: Callable = subprocess.run,
                          system: Optional[str] = None) -> List[str]:
    """Next hops of the IPv6 default route(s). Empty on any failure."""
    system = system or platform.system()
    kw: dict = {"capture_output": True, "text": True, "timeout": 5}
    if system == "Linux" and run is subprocess.run:
        try:
            return netlink.gateways6()
        except OSError:
            log.debug("ipv6_health: the kernel does not say it", exc_info=True)      # then the command
    if system == "Windows":
        args, rx = ["route", "print", "-6"], _WIN_DEFAULT_RE
        kw.update(encoding="oem", errors="replace",
                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    elif system == "Darwin":
        args, rx = ["netstat", "-rn", "-f", "inet6"], _MAC_DEFAULT_RE
    else:
        args, rx = ["ip", "-6", "route", "show", "default"], _LINUX_DEFAULT_RE
    try:
        out = run(args, **kw).stdout or ""
    except Exception:
        log.debug("ipv6_health: %s failed", args[0], exc_info=True)
        return []
    gws: List[str] = []
    for gw in rx.findall(out):
        if gw.lower() != "on-link" and gw not in gws:
            gws.append(gw)
    return gws


def check(
    fallback_fn: Callable[[], Optional[FallbackResult]] = measure_fallback,
    addresses_fn: Callable[[], List[str]] = global_ipv6_addresses,
    gateways_fn: Callable[[], List[str]] = ipv6_default_gateways,
    ping_fn: Callable[[str], float] = lambda host: icmp_ping(host, timeout=PING6_TIMEOUT_S),
) -> Ipv6Check:
    """Run every IPv6 check (~1–3 s). Never raises."""
    out = Ipv6Check(ping6_target=load_probe_settings().ipv6_ping_host)
    for name, fn in (("fallback", fallback_fn), ("global_addresses", addresses_fn),
                     ("default_gateways", gateways_fn)):
        try:
            value = fn()
            if value is not None:
                setattr(out, name, value)
        except Exception:
            log.debug("ipv6_health: %s check failed", name, exc_info=True)
    if out.global_addresses:
        try:
            out.ping6_ok = ping_fn(out.ping6_target) >= 0
        except Exception:
            log.debug("ipv6_health: IPv6 ping failed to run", exc_info=True)
    return out


# ── Findings ─────────────────────────────────────────────────────────────────

def _secs(ms: float) -> str:
    return f"{ms / 1000:.2f} s" if ms >= 100 else f"{ms:.0f} ms"


_IN_WINDOWS = ("(Control Panel → Network Connections → right-click the adapter → Properties → "
               "untick \"Internet Protocol Version 6 (TCP/IPv6)\")")
_DISABLE_IPV6 = (
    "Turn IPv6 off for this network adapter {where}, or turn IPv6 "
    "off in the router. If you already turned it off in the router, the computer may still hold "
    "a stale IPv6 gateway: turn Wi-Fi off and on again (or restart) to clear it. Then run this "
    "check again — new connections should start in about {v4}.")


def ipv6_findings(res: Ipv6Check) -> List[CorrelatedFinding]:
    findings: List[CorrelatedFinding] = []
    windows = platform.system() == "Windows"
    in_settings = "in your desktop's network settings"
    here = ("untick \"Internet Protocol Version 6 (TCP/IPv6)\" on this adapter" if windows else
            f"turn it off for this adapter {in_settings}")
    renew = ("run \"ipconfig /release6\" then \"ipconfig /renew6\" in an administrator Command Prompt" if windows else
             "unplug the cable and plug it in again")
    fb = res.fallback
    pen = fb.penalty_ms if fb is not None else None
    if fb is not None and pen is not None and fb.first_family == "ipv6" and pen >= PENALTY_MIN_MS:
        how = ("IPv6 connections did not get through at all" if fb.ipv6_ms == -1.0
               else "IPv6 connections were much slower")
        findings.append(CorrelatedFinding(
            source="IPv6 Check",
            category=CAT_IPV6_FALLBACK,
            severity=MEDIUM,
            headline="Every new connection waits for IPv6 before falling back to IPv4",
            detail=(f"Your computer tries IPv6 first, but {how}. So each new connection waits "
                    f"about {_secs(pen)} before it tries IPv4: connecting to {fb.host} took "
                    f"{_secs(fb.system_ms)} the way your system does it, against {_secs(fb.ipv4_ms)} "
                    "over IPv4 directly. A web page opens dozens of connections, so pages feel "
                    "sluggish while ping, DNS and speed tests all look fine."),
            remediation=_DISABLE_IPV6.format(where=_IN_WINDOWS if windows else in_settings, v4=_secs(fb.ipv4_ms)),
            verify_step="Run What's Wrong? again — this finding disappears when the delay is gone.",
        ))

    if res.global_addresses and res.ping6_ok is False:
        findings.append(CorrelatedFinding(
            source="IPv6 Check",
            category=CAT_IPV6_HALF,
            severity=MEDIUM,
            headline="IPv6 is only half working",
            detail=(f"This computer has an IPv6 internet address, {res.global_addresses[0]}, "
                    f"but IPv6 traffic does not reach the internet: a ping to the configured IPv6 target over "
                    f"IPv6 ({res.ping6_target}) got no answer. Apps that try IPv6 first wait "
                    "before falling back to IPv4, and some give up — Windows may even show "
                    "'No internet' while websites still open."),
            remediation=("Restart the router and modem first. If it comes back, turn IPv6 off in "
                         f"the router (or {here}) until your ISP fixes it — tell them IPv6 gets an address "
                         "but no traffic through."),
            verify_step="Run What's Wrong? again — fixed when this finding is gone.",
        ))

    if not res.global_addresses and res.default_gateways:
        findings.append(CorrelatedFinding(
            source="IPv6 Check",
            category=CAT_IPV6_STALE_GW,
            severity=LOW,
            headline="A leftover IPv6 gateway is still configured",
            detail=(f"This computer still has an IPv6 default gateway, {res.default_gateways[0]}, "
                    "but no IPv6 internet address. That usually happens after IPv6 was turned "
                    "off in the router: the route lingers, or the router still announces itself "
                    "as an IPv6 gateway. It is harmless while nothing uses it, but some apps and "
                    "Windows' own internet check can try IPv6 first and stall."),
            remediation=(f"Turn Wi-Fi off and on, or {renew}. If the "
                         "gateway comes back, the router is still announcing IPv6: turn IPv6 "
                         f"fully off there, or {here}."),
            verify_step="Run What's Wrong? again — fixed when this finding is gone.",
        ))
    return findings
