"""
Module 5 — DNS Failure & Micro-Outage Correlator

Simultaneously:
  - Pings 1.1.1.1, 8.8.8.8, and the local gateway (60 pings, 1/sec each)
  - Performs DNS resolution timing every 3 seconds for 5 common domains

Detects:
  - Micro-outages (>3 consecutive timeouts)
  - STP reconvergence signature (15-45s outage window then full recovery)
  - DNS-specific failure (pings succeed but DNS times out)

Emits data points as they arrive so the UI can draw a live graph.
"""

import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from modules.probe_settings import DEFAULTS, load_probe_settings
from modules.utils_net import icmp_ping

PING_TARGETS = list(reversed(DEFAULTS.availability_hosts))  # gateway added dynamically
DNS_DOMAINS = list(DEFAULTS.comparison_domains)
DNS_INTERVAL = 3      # seconds between DNS resolution attempts
PING_COUNT = 60       # total pings per target
PING_INTERVAL = 1.0   # seconds between each ping

# STP reconvergence window (seconds)
STP_MIN_OUTAGE = 15
STP_MAX_OUTAGE = 45


@dataclass
class PingPoint:
    timestamp: float
    target: str
    rtt_ms: Optional[float]   # None = timeout
    is_timeout: bool = False


@dataclass
class DnsPoint:
    timestamp: float
    domain: str
    rtt_ms: Optional[float]
    resolved: bool = True


@dataclass
class CorrelatorResult:
    ping_series: List[PingPoint] = field(default_factory=list)
    dns_series: List[DnsPoint] = field(default_factory=list)
    micro_outages: List[dict] = field(default_factory=list)   # {start, end, duration, target}
    stp_signatures: List[dict] = field(default_factory=list)  # {start, end, duration, target}
    dns_only_failures: bool = False
    no_internet: bool = False       # nothing on the internet answered during the whole test
    plain_verdict: str = ""


# ---------------------------------------------------------------------------
# Low-level helpers
# ---------------------------------------------------------------------------

def _ping_once(target: str, timeout_sec: int = 2) -> Optional[float]:
    """Return RTT in ms, or None on timeout/failure."""
    rtt = icmp_ping(target, timeout=float(timeout_sec))
    return rtt if rtt >= 0 else None


def _dns_resolve(domain: str) -> Optional[float]:
    """Return resolution time in ms, or None on failure."""
    try:
        start = time.perf_counter()
        socket.getaddrinfo(domain, 80, type=socket.SOCK_STREAM)
        return (time.perf_counter() - start) * 1000
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Outage detection helpers
# ---------------------------------------------------------------------------

def _find_outages(series: List[PingPoint]) -> Tuple[List[dict], List[dict]]:
    """
    Returns (micro_outages, stp_signatures).
    micro_outage: >3 consecutive timeouts.
    stp_signature: an outage of 15–45 seconds that is over. Whose outage decides: only the
    router's own can be one (``scan``).
    """
    micro: List[dict] = []
    stp: List[dict] = []

    if not series:
        return micro, stp

    consecutive_timeout = 0
    outage_start: Optional[float] = None

    for i, pt in enumerate(series):
        if pt.is_timeout:
            consecutive_timeout += 1
            if consecutive_timeout == 1:
                outage_start = pt.timestamp
        else:
            if consecutive_timeout > 3 and outage_start is not None:
                duration = pt.timestamp - outage_start
                entry = {
                    "start": outage_start,
                    "end": pt.timestamp,
                    "duration": round(duration, 1),
                    "target": pt.target,
                    "consecutive_drops": consecutive_timeout,
                }
                micro.append(entry)
                if STP_MIN_OUTAGE <= duration <= STP_MAX_OUTAGE:
                    stp.append(entry)
            consecutive_timeout = 0
            outage_start = None

    # Handle trailing outage
    if consecutive_timeout > 3 and outage_start is not None:
        last_ts = series[-1].timestamp
        duration = last_ts - outage_start
        entry = {
            "start": outage_start,
            "end": last_ts,
            "duration": round(duration, 1),
            "target": series[-1].target,
            "consecutive_drops": consecutive_timeout,
        }
        micro.append(entry)      # no recovery seen, so no signature

    return micro, stp


def _spells(outages: List[dict]) -> List[float]:
    """Seconds of each outage, counting the addresses that were silent together once."""
    merged: List[List[float]] = []
    for start, end in sorted((o["start"], o["end"]) for o in outages):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [end - start for start, end in merged]


def _listed(names: List[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _in_plain_words(result: CorrelatorResult, gateway: Optional[str],
                    blocked: List[str]) -> str:
    """What happened, whether it matters and what it points to."""
    router_failed = any(p.is_timeout for p in result.ping_series if p.target == gateway)
    said = []
    if result.no_internet:
        if not gateway:
            said.append("No internet connection during this test: no test address answered.")
        elif all(p.is_timeout for p in result.ping_series if p.target == gateway):
            said.append("No connection during this test: neither your router nor any test "
                        "address answered.")
        else:
            said.append("No internet connection during this test: no test address answered, "
                        "but your router did.")
    elif result.stp_signatures:
        said.append(f"Your router stopped answering for {result.stp_signatures[0]['duration']:.0f} "
                    "seconds and then came back. A Wi-Fi reconnect does that, and so does a "
                    "wrongly connected switch (STP reconvergence).")
    elif result.micro_outages:
        spells = _spells(result.micro_outages)
        silent = sorted({o["target"] for o in result.micro_outages})
        length = f"{max(spells):.0f} seconds"
        said.append((f"1 outage of {length}" if len(spells) == 1
                     else f"{len(spells)} outages, the longest {length}")
                    + f": {_listed(silent)} did not answer."
                    + (" Your router did, so the problem was beyond it."
                       if gateway and not router_failed else ""))
    if result.dns_only_failures:
        said.append("Names could not be looked up (DNS) although pings were answered. The DNS "
                    "server of your router or provider does not answer; What's Wrong? checks it.")
    if not said:
        said.append("No outages: every test address answered for the whole minute."
                    if not blocked else "No outages.")
    if blocked:
        said.append(f"{_listed(blocked)} never answered a ping, although the internet works: "
                    "this network probably blocks that.")
    return " ".join(said)


def _dns_rounds(domains: List[str], result: CorrelatorResult, lock, start_time: float,
                stopped: Callable[[], bool], on_dns: Optional[Callable[[DnsPoint], None]]) -> None:
    """Look every name up once in DNS_INTERVAL seconds until the minute is over."""
    def over() -> bool:
        return stopped() or time.time() - start_time >= PING_COUNT

    for _round in range(0, PING_COUNT, DNS_INTERVAL):
        if over():
            return
        ts = time.time() - start_time
        for domain in domains:
            if over():          # a lookup that times out takes many seconds
                return
            rtt = _dns_resolve(domain)
            pt = DnsPoint(timestamp=ts, domain=domain, rtt_ms=rtt, resolved=(rtt is not None))
            with lock:
                result.dns_series.append(pt)
            if on_dns:
                on_dns(pt)
        time.sleep(DNS_INTERVAL)


# ---------------------------------------------------------------------------
# Main scan
# ---------------------------------------------------------------------------

def scan(
    gateway_ip: Optional[str] = None,
    on_ping: Optional[Callable[[PingPoint], None]] = None,
    on_dns: Optional[Callable[[DnsPoint], None]] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
    stop_event: Optional[threading.Event] = None,
) -> CorrelatorResult:
    """
    Run the DNS / ping correlator for PING_COUNT seconds, however long the time-outs are.
    Fires callbacks with live data points for graph rendering.
    """
    probes = load_probe_settings()
    targets = (list(reversed(probes.availability_hosts))
               if probes.ping_hosts == DEFAULTS.ping_hosts else list(probes.ping_hosts))
    domains = probes.comparison_domains
    if gateway_ip and gateway_ip not in targets:
        targets.append(gateway_ip)

    result = CorrelatorResult()
    lock = threading.Lock()
    start_time = time.time()

    def _stopped() -> bool:
        return bool(stop_event and stop_event.is_set())

    dns_thread = threading.Thread(
        target=_dns_rounds, args=(domains, result, lock, start_time, _stopped, on_dns), daemon=True)
    dns_thread.start()

    # ---- Ping loop (sequential per-second, multi-target in threads) ----
    per_target: Dict[str, List[PingPoint]] = {t: [] for t in targets}

    for _round in range(PING_COUNT):            # one a second; fewer when they time out
        remaining = PING_COUNT - int(time.time() - start_time)
        if remaining <= 0 or _stopped():
            break
        if progress_cb:
            progress_cb(f"Ping/DNS correlation: {remaining}s remaining...")

        tick_start = time.time()
        ping_results: Dict[str, Optional[float]] = {}
        threads = []

        def _do_ping(tgt: str):
            ping_results[tgt] = _ping_once(tgt)

        for t in targets:
            th = threading.Thread(target=_do_ping, args=(t,), daemon=True)
            th.start()
            threads.append(th)
        for th in threads:
            th.join(timeout=4)

        ts = time.time() - start_time
        for t in targets:
            rtt = ping_results.get(t)
            pt = PingPoint(
                timestamp=ts,
                target=t,
                rtt_ms=rtt,
                is_timeout=(rtt is None),
            )
            with lock:
                result.ping_series.append(pt)
                per_target[t].append(pt)
            if on_ping:
                on_ping(pt)

        # Sleep remaining of this second
        elapsed_this_tick = time.time() - tick_start
        sleep_time = max(0.0, PING_INTERVAL - elapsed_this_tick)
        if sleep_time > 0:
            time.sleep(sleep_time)

    dns_thread.join(timeout=5)

    # ---- Analysis ----
    outside = [t for t in targets if t != gateway_ip]
    silent = [t for t in outside if per_target[t] and all(p.is_timeout for p in per_target[t])]
    blocked: List[str] = []
    if silent and len(silent) < len(outside):
        blocked = silent                       # the others answered: blocked here, no outage
    elif silent and not _stopped():
        from modules.internet_state import check_internet
        result.no_internet = not check_internet().works
        blocked = [] if result.no_internet else silent
    for t, series in per_target.items():
        if t in blocked:
            continue
        m, s = _find_outages(series)
        result.micro_outages.extend(m)
        if t == gateway_ip:
            # A port that a switch blocks cuts off the router too. Twenty seconds without
            # internet while the router answers is the provider's business, not a switch's.
            result.stp_signatures.extend(s)

    # DNS-only failure: pings succeed but DNS fails
    total_dns = len(result.dns_series)
    failed_dns = sum(1 for d in result.dns_series if not d.resolved)
    # Check whether the same window had successful pings
    if total_dns > 0 and failed_dns / total_dns > 0.3:
        # Check if pings succeeded during same period
        pings = [p for p in result.ping_series if p.target not in blocked]
        total_pings = len(pings)
        failed_pings = sum(1 for p in pings if p.is_timeout)
        if total_pings > 0 and failed_pings / total_pings < 0.1:
            result.dns_only_failures = True

    result.plain_verdict = _in_plain_words(result, gateway_ip, blocked)
    return result
