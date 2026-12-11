"""Connection watch — layered probes on one clock, for intermittent drops.

Behind What's Wrong? → "My connection keeps dropping". A one-shot diagnosis
takes a single snapshot, so a fault that comes and goes every minute is
usually missed — and a ping-only check misses the hardest case entirely:
ping and DNS keep working while *new TCP connections* to the internet fail
(observed on a real 4G/5G line, 2026-12-02).

Every ``interval_s`` seconds, one *round* runs all probes in parallel so they
share a timestamp:

  gateway_ping   ICMP to the default gateway            (Wi-Fi / local link)
  modem_tcp      TCP to the modem's management port     (router ↔ modem)
  public_ping    ICMP to 1.1.1.1                         (modem / ISP link)
  dns_system     DNS query to the configured resolver    (DNS)
  dns_direct     DNS query to a public resolver          (comparison only)
  tcp_internet   TCP 443 to 3 sites; 2 of 3 must connect (connections cut beyond router)
  web_check      Windows' own connectivity test URL      (OS "No internet" indicator)

Each round is labelled by the first rung that failed (``classify_round``),
consecutive failed rounds are merged into episodes (``analyse``), and each
failing layer becomes one plain-English ``CorrelatedFinding``
(``watch_findings``, in modules/layer_watch_findings.py)
that the Root Cause Correlator folds into the result.

A probe that never succeeded while the path beyond it worked (ICMP blocked by
the router, modem page unreachable, connectivity URL filtered) is reported as
not testable rather than as an outage.

Pure Python — no PyQt imports. Called from workers/diagnosis_worker.py.
"""
from __future__ import annotations

import ipaddress
import logging
import random
import socket
import struct
import threading
import time
import urllib.request
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable, Dict, FrozenSet, List, Optional, Tuple
from urllib.parse import urlsplit

from modules.connection_timing import SetupTiming, measure
from modules.load_burst import LOAD_SECONDS, BurstResult
from modules.probe_settings import DEFAULTS, ProbeSettings, load_probe_settings
from modules.utils_net import icmp_ping, tcp_probe

log = logging.getLogger(__name__)

__all__ = [
    "ProbeRound", "Episode", "WatchResult", "WatchUpdate",
    "classify_round", "analyse", "build_result", "run_watch",
    "find_modem_host",
    "WATCH_CATEGORIES",
]

# ── Layers (first failing rung wins) ─────────────────────────────────────────

LAYER_HEALTHY    = "healthy"
LAYER_LOCAL_LINK = "local_link"
LAYER_ROUTER     = "router"
LAYER_UPSTREAM   = "upstream"
LAYER_DNS        = "dns"
LAYER_TCP        = "tcp_beyond_router"
LAYER_OS_CHECK   = "os_check"

# Finding categories — also used by "Verify this fix" to re-run only the watch.
CAT_LOCAL_LINK = "Device Losing Link to Router"
CAT_ROUTER     = "Router Losing Link to Modem"
CAT_UPSTREAM   = "Internet Link Dropping (Modem or ISP)"
CAT_DNS        = "DNS Lookups Failing"
CAT_TCP        = "Connections Cut Beyond Router"
CAT_OS_CHECK   = "OS Connectivity Check Failing"
CAT_TCP_SLOW   = "Connections Slow to Start"
# From connection setup timing (modules/connection_timing.py), one per slow layer.
CAT_SETUP_DNS    = "Slow Name Lookups When Connecting"
CAT_SETUP_SYN    = "Connections Stall While Opening"
CAT_SETUP_TLS    = "Packets Lost During Secure Handshake"
CAT_SETUP_SERVER = "Websites Slow to Answer"
CAT_LOAD         = "Connections Fail Under Load"

_LAYER_CATEGORY = {
    LAYER_LOCAL_LINK: CAT_LOCAL_LINK,
    LAYER_ROUTER:     CAT_ROUTER,
    LAYER_UPSTREAM:   CAT_UPSTREAM,
    LAYER_DNS:        CAT_DNS,
    LAYER_TCP:        CAT_TCP,
    LAYER_OS_CHECK:   CAT_OS_CHECK,
}
WATCH_CATEGORIES: FrozenSet[str] = frozenset(_LAYER_CATEGORY.values()) | {
    CAT_TCP_SLOW, CAT_SETUP_DNS, CAT_SETUP_SYN, CAT_SETUP_TLS, CAT_SETUP_SERVER, CAT_LOAD}

# ── Probe configuration ──────────────────────────────────────────────────────

PUBLIC_PING_TARGET = DEFAULTS.quick_ping_host
TCP_TARGETS = DEFAULTS.tcp_hosts
DNS_QUERY_NAME = DEFAULTS.dns_name
NCSI_URL = DEFAULTS.web_url
_NCSI_BODY = b"Microsoft Connect Test"

GATEWAY_PING_TIMEOUT_S = 1.0
PUBLIC_PING_TIMEOUT_S  = 2.0
TCP_TIMEOUT_S          = 3.0   # Windows' own SYN timeout is ~21 s; keep rounds on the clock
DNS_TIMEOUT_S          = 2.5
WEB_TIMEOUT_S          = 3.0
_ROUND_DEADLINE_S      = 6.0
# One worker per probe in a round (4 fixed + gateway + modem + TCP targets) with
# headroom: a probe left queued behind a slow one would time out as a false drop.
_POOL_WORKERS          = 16

# Connection setup timing (DNS → TCP → TLS → first byte) runs every few rounds
# on its own thread: a sample with lost SYNs can take 15 s and must not hold up
# the 2-second probe clock.
SETUP_EVERY_ROUNDS = 5

# Optional load test: a download burst starting this far into the watch, so
# there are idle rounds on both sides to compare with.
LOAD_START_S = 30.0

# A TCP connect that succeeds only after ~1 s needed a SYN retransmit: its
# first packet was lost. Healthy lines connect in tens of ms. Frequent retries
# with ping still fine are the early form of "connections cut beyond router".
SYN_RETRY_MS = 900.0

# Common management addresses of modems / ISP boxes sitting in front of the
# user's own router (ZTE/Huawei 5G units in bridge mode, DOCSIS cable modems,
# ISP routers in double-NAT setups).
MODEM_CANDIDATES: Tuple[str, ...] = (
    "192.168.254.1", "192.168.100.1", "192.168.8.1",
    "192.168.1.1", "192.168.0.1", "192.168.1.254",
)
_MODEM_PORTS = (80, 443)
_MODEM_PROBE_TIMEOUT_S = 0.8

# Probes that may be "not testable" (never answered although the path beyond
# them worked) mapped to the probes whose success proves the path worked.
_UNTESTABLE_EVIDENCE: Dict[str, Tuple[str, ...]] = {
    "gateway_ping": ("public_ping", "tcp_internet"),
    "modem_tcp":    ("public_ping", "tcp_internet"),
    "public_ping":  ("tcp_internet",),
    "web_check":    ("tcp_internet",),
}


# ── Data types ────────────────────────────────────────────────────────────────

@dataclass
class ProbeRound:
    """One round of probes. ``None`` = probe not run (e.g. modem unknown)."""
    ts: float
    gateway_ping: Optional[bool] = None
    modem_tcp: Optional[bool] = None
    public_ping: Optional[bool] = None
    dns_system: Optional[bool] = None
    dns_direct: Optional[bool] = None
    tcp_internet: Optional[bool] = None
    web_check: Optional[bool] = None
    tcp_detail: Dict[str, bool] = field(default_factory=dict)
    tcp_ms: Dict[str, float] = field(default_factory=dict)   # connect time; -1 = failed
    ms: Dict[str, float] = field(default_factory=dict)       # per-probe time; -1 = failed
    under_load: bool = False   # taken while the optional load burst was running


@dataclass
class Episode:
    """Consecutive rounds that failed at the same layer."""
    layer: str
    start_ts: float
    end_ts: float
    rounds: int
    samples: List[ProbeRound] = field(default_factory=list, repr=False)


@dataclass
class WatchResult:
    rounds: List[ProbeRound]
    episodes: List[Episode]
    untestable: FrozenSet[str]
    duration_s: float
    gateway_ip: Optional[str] = None
    modem_host: Optional[str] = None
    modem_port: Optional[int] = None
    dns_server: Optional[str] = None
    direct_dns_server: Optional[str] = None
    tcp_targets: Tuple[str, ...] = ()
    stopped_early: bool = False
    setup_timings: List[SetupTiming] = field(default_factory=list)
    # modem_signal_log rows around the watch (ModemSignalPoint), attached by the
    # worker from MetricStore; modules/modem_context.py pairs them with drops.
    modem_samples: list = field(default_factory=list)
    load: Optional[BurstResult] = None   # the optional load burst, when one ran
    public_ping_target: str = PUBLIC_PING_TARGET
    dns_name: str = DNS_QUERY_NAME
    web_url: str = NCSI_URL

    @property
    def failed_rounds(self) -> int:
        return sum(e.rounds for e in self.episodes)

    def connect_stats(self) -> Tuple[int, int, int]:
        """(TCP connect attempts, attempts that needed a retry, attempts that failed)."""
        return _connect_stats(self.rounds)

    def lost_syn_pct(self) -> Optional[float]:
        """% of TCP connects that lost at least one SYN, or None if none were tried.

        A connect that succeeded only after ~1 s lost one SYN (Windows retries
        after 1 s, then 2, 4, 8 s); one not done within TCP_TIMEOUT_S lost two.
        """
        return _lost_syn_pct(self.rounds)


@dataclass
class WatchUpdate:
    """One live update per round, for the on-screen layer ladder."""
    round: ProbeRound
    layer: str                       # classification of this round
    untestable: FrozenSet[str]       # probes excused so far (never answered, path beyond OK)
    elapsed_s: float
    total_s: float
    drops: int                       # episodes so far
    lost_syn_pct: Optional[float]    # so far; None until a TCP connect was timed
    last_drop: Optional[Episode]
    context: dict                    # gateway_ip, modem_host, modem_port, dns servers, tcp_targets
    setup: Optional[SetupTiming] = None   # connection setup sample that finished this round
    load_active: bool = False             # the optional load burst is running


def _connect_stats(rounds: List[ProbeRound]) -> Tuple[int, int, int]:
    attempts = retried = failed = 0
    for r in rounds:
        for ms in r.tcp_ms.values():
            attempts += 1
            if ms < 0:
                failed += 1
            elif ms >= SYN_RETRY_MS:
                retried += 1
    return attempts, retried, failed


def _lost_syn_pct(rounds: List[ProbeRound]) -> Optional[float]:
    attempts, retried, failed = _connect_stats(rounds)
    if not attempts:
        return None
    return round(100.0 * (retried + failed) / attempts, 1)


@dataclass
class _Context:
    gateway_ip: Optional[str]
    modem_host: Optional[str]
    modem_port: Optional[int]
    dns_server: Optional[str]
    direct_dns_server: str
    tcp_targets: Dict[str, str]   # display name -> address to connect to
    probes: ProbeSettings = DEFAULTS


# ── Classification ───────────────────────────────────────────────────────────

def classify_round(r: ProbeRound, untestable: FrozenSet[str] = frozenset()) -> str:
    """Walk the ladder from the device outward; the first "no" names the layer."""
    def failed(name: str) -> bool:
        return name not in untestable and getattr(r, name) is False

    if failed("gateway_ping"):
        return LAYER_LOCAL_LINK
    if failed("modem_tcp"):
        return LAYER_ROUTER
    if failed("public_ping"):
        return LAYER_UPSTREAM
    # Apps use the system resolver; the direct query only stands in when the
    # system resolver could not be tested. When *both* resolvers are silent and
    # TCP fails too while ping works, DNS is a victim, not the cause: the path
    # beyond the router is dropping everything but ICMP — fall through to TCP.
    dns_failed = r.dns_system is False or (r.dns_system is None and r.dns_direct is False)
    if dns_failed:
        dns_is_victim = r.dns_direct is False and r.tcp_internet is False
        if not dns_is_victim:
            return LAYER_DNS
    if failed("tcp_internet"):
        return LAYER_TCP
    if failed("web_check"):
        return LAYER_OS_CHECK
    return LAYER_HEALTHY


def _find_untestable(rounds: List[ProbeRound]) -> FrozenSet[str]:
    out = set()
    for probe, evidence in _UNTESTABLE_EVIDENCE.items():
        if any(getattr(r, probe) is True for r in rounds):
            continue
        if not any(getattr(r, probe) is False for r in rounds):
            continue  # never run — nothing to excuse
        if any(getattr(r, ev) is True for r in rounds for ev in evidence):
            out.add(probe)
    return frozenset(out)


def analyse(rounds: List[ProbeRound]) -> Tuple[List[Episode], FrozenSet[str]]:
    """Group failed rounds into episodes. Returns (episodes, untestable probes)."""
    untestable = _find_untestable(rounds)
    episodes: List[Episode] = []
    current: Optional[Episode] = None
    for r in rounds:
        layer = classify_round(r, untestable)
        if layer == LAYER_HEALTHY:
            current = None
            continue
        if current is not None and current.layer == layer:
            current.end_ts = r.ts
            current.rounds += 1
            current.samples.append(r)
        else:
            current = Episode(layer=layer, start_ts=r.ts, end_ts=r.ts, rounds=1, samples=[r])
            episodes.append(current)
    return episodes, untestable


def build_result(rounds: List[ProbeRound], duration_s: float,
                 setup_timings: Optional[List[SetupTiming]] = None, **context) -> WatchResult:
    episodes, untestable = analyse(rounds)
    return WatchResult(rounds=list(rounds), episodes=episodes, untestable=untestable,
                       duration_s=duration_s, setup_timings=list(setup_timings or []), **context)


def _setup_sampler(ctx: "_Context") -> Callable[[], SetupTiming]:
    """Time one HTTPS connection per call, rotating through the TCP targets."""
    hosts = list(ctx.tcp_targets) or list(TCP_TARGETS)
    state = {"i": 0}

    def _sample() -> SetupTiming:
        host = hosts[state["i"] % len(hosts)]
        state["i"] += 1
        return measure(host)
    return _sample


# ── Real probes ──────────────────────────────────────────────────────────────

def _dns_answers(name: str, server: str, timeout: float = DNS_TIMEOUT_S) -> bool:
    """True when ``server`` answers an A query for ``name`` with RCODE 0 and ≥1 answer.

    Header-only check, so a CNAME-first answer still counts — the question is
    whether the resolver works, not what the name resolves to.
    """
    tid = random.randint(0, 0xFFFF)
    query = struct.pack(">HHHHHH", tid, 0x0100, 1, 0, 0, 0)
    for label in name.rstrip(".").split("."):
        query += bytes([len(label)]) + label.encode()
    query += b"\x00" + struct.pack(">HH", 1, 1)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(timeout)
            s.sendto(query, (server, 53))
            data, _ = s.recvfrom(512)
    except OSError:
        return False
    if len(data) < 12:
        return False
    rid, flags, _qd, ancount = struct.unpack(">HHHH", data[:8])
    return rid == tid and (flags & 0x000F) == 0 and ancount > 0


def _system_dns_ok(server: Optional[str], name: str = DNS_QUERY_NAME) -> bool:
    if server:
        return _dns_answers(name, server)
    try:
        return bool(socket.getaddrinfo(name, 443, socket.AF_INET))
    except OSError:
        return False


def _web_check(url: str = NCSI_URL) -> bool:
    req = urllib.request.Request(url, headers={"User-Agent": "NetSentinel"})
    try:
        with urllib.request.urlopen(req, timeout=WEB_TIMEOUT_S) as resp:  # noqa: S310 — validated HTTP(S) setting
            if urlsplit(resp.geturl()).hostname != urlsplit(req.full_url).hostname:
                # A captive portal's redirect to its login page is not success; an
                # http -> https upgrade or a path change on the same host is.
                return False
            if url == NCSI_URL:
                return resp.status == 200 and resp.read(64).startswith(_NCSI_BODY)
            return resp.status in (200, 204)
    except Exception:
        # Any failure (timeout, proxy, HTTP error) is the probe's answer: check failed.
        log.debug("layer_watch: connectivity check failed", exc_info=True)
        return False


def _ipv4_or_none(value: str) -> Optional[str]:
    try:
        return str(ipaddress.IPv4Address(value))
    except ValueError:
        return None


def find_modem_host(
    gateway_ip: Optional[str],
    configured: Optional[str] = None,
    tcp_fn: Callable = tcp_probe,
) -> Optional[Tuple[str, int]]:
    """Find a modem / ISP box in front of the router by its management port.

    ``configured`` (the user's modem plugin address) is tried first, then
    well-known addresses — skipping the gateway itself and anything on the
    gateway's own /24, which would be a LAN device, not the modem.
    """
    gw_net = None
    if gateway_ip and _ipv4_or_none(gateway_ip):
        gw_net = ipaddress.IPv4Network(f"{gateway_ip}/24", strict=False)
    candidates: List[str] = []
    if configured and configured != gateway_ip:
        candidates.append(configured)
    for c in MODEM_CANDIDATES:
        if c == gateway_ip or c in candidates:
            continue
        if gw_net is not None and ipaddress.IPv4Address(c) in gw_net:
            continue
        candidates.append(c)
    pairs = [(h, p) for h in candidates for p in _MODEM_PORTS]
    if not pairs:
        return None
    with ThreadPoolExecutor(max_workers=len(pairs), thread_name_prefix="ModemFind") as ex:
        oks = list(ex.map(lambda hp: bool(tcp_fn(hp[0], hp[1], timeout=_MODEM_PROBE_TIMEOUT_S)[0]), pairs))
    for (host, port), ok in zip(pairs, oks):
        if ok:
            return host, port
    return None


def _resolve_context(gateway_ip: Optional[str], modem_host: Optional[str]) -> _Context:
    dns_server: Optional[str] = None
    try:
        from modules.utils_net import get_network_info
        info = get_network_info()
        gateway_ip = gateway_ip or info.get("gateway") or None
        for s in info.get("dns_servers") or []:
            if _ipv4_or_none(s):
                dns_server = s
                break
    except Exception:
        log.debug("layer_watch: get_network_info failed", exc_info=True)
    probes = load_probe_settings()
    direct = next((ip for ip in probes.dns_servers if ip != dns_server), probes.dns_servers[0])

    modem = find_modem_host(gateway_ip, configured=modem_host)

    # Resolve TCP targets once up front so the TCP rung does not depend on DNS.
    targets: Dict[str, str] = {}
    for host in probes.tcp_hosts:
        try:
            targets[host] = str(socket.getaddrinfo(host, 443, socket.AF_INET)[0][4][0])
        except OSError:
            targets[host] = host
    return _Context(
        gateway_ip=gateway_ip,
        modem_host=modem[0] if modem else None,
        modem_port=modem[1] if modem else None,
        dns_server=dns_server,
        direct_dns_server=direct,
        tcp_targets=targets,
        probes=probes,
    )


def _ping_job(host: str, timeout: float) -> Tuple[bool, float]:
    rtt = icmp_ping(host, timeout=timeout)
    return rtt >= 0, rtt


def _tcp_job(host: str, port: int) -> Tuple[bool, float]:
    ok, ms, _err = tcp_probe(host, port, timeout=TCP_TIMEOUT_S)
    return ok, (ms if ok else -1.0)


def _timed_job(fn: Callable[[], bool]) -> Tuple[bool, float]:
    # perf_counter, not monotonic: the latter ticks every ~15.6 ms on Windows.
    t0 = time.perf_counter()
    ok = bool(fn())
    return ok, ((time.perf_counter() - t0) * 1000.0 if ok else -1.0)


def _probe_round(ctx: _Context, pool: ThreadPoolExecutor) -> ProbeRound:
    ts = time.time()
    jobs: Dict[str, Callable[[], Tuple[bool, float]]] = {
        "public_ping": lambda: _ping_job(ctx.probes.quick_ping_host, PUBLIC_PING_TIMEOUT_S),
        "dns_system":  lambda: _timed_job(lambda: _system_dns_ok(ctx.dns_server, ctx.probes.dns_name)),
        "dns_direct":  lambda: _timed_job(lambda: _dns_answers(ctx.probes.dns_name, ctx.direct_dns_server)),
        "web_check":   lambda: _timed_job(lambda: _web_check(ctx.probes.web_url)),
    }
    if ctx.gateway_ip:
        gw = ctx.gateway_ip
        jobs["gateway_ping"] = lambda: _ping_job(gw, GATEWAY_PING_TIMEOUT_S)
    if ctx.modem_host and ctx.modem_port:
        mh, mp = ctx.modem_host, ctx.modem_port
        jobs["modem_tcp"] = lambda: _tcp_job(mh, mp)
    futures = {k: pool.submit(fn) for k, fn in jobs.items()}
    tcp_futures = {name: pool.submit(tcp_probe, addr, 443, TCP_TIMEOUT_S)
                   for name, addr in ctx.tcp_targets.items()}
    results: Dict[str, bool] = {}
    probe_ms: Dict[str, float] = {}
    for k, fut in futures.items():
        try:
            ok, ms = fut.result(timeout=_ROUND_DEADLINE_S)
            results[k], probe_ms[k] = bool(ok), float(ms)
        except Exception:
            # Timed out or raised — recorded as a failed probe in this round.
            log.debug("layer_watch: probe %s failed", k, exc_info=True)
            results[k], probe_ms[k] = False, -1.0

    tcp_ms: Dict[str, float] = {}
    for name, tfut in tcp_futures.items():
        try:
            ok, ms, _err = tfut.result(timeout=_ROUND_DEADLINE_S)
            tcp_ms[name] = float(ms) if ok else -1.0
        except Exception:
            log.debug("layer_watch: TCP probe %s failed", name, exc_info=True)
            tcp_ms[name] = -1.0
    tcp_detail = {name: ms >= 0 for name, ms in tcp_ms.items()}
    tcp_ok: Optional[bool] = None
    if tcp_detail:
        tcp_ok = sum(tcp_detail.values()) * 2 > len(tcp_detail)
    return ProbeRound(
        ts=ts,
        gateway_ping=results.get("gateway_ping"),
        modem_tcp=results.get("modem_tcp"),
        public_ping=results.get("public_ping"),
        dns_system=results.get("dns_system"),
        dns_direct=results.get("dns_direct"),
        tcp_internet=tcp_ok,
        web_check=results.get("web_check"),
        tcp_detail=tcp_detail,
        tcp_ms=tcp_ms,
        ms=probe_ms,
    )


# ── Watch loop ───────────────────────────────────────────────────────────────

def run_watch(
    gateway_ip: Optional[str] = None,
    modem_host: Optional[str] = None,
    duration_s: float = 120.0,
    interval_s: float = 2.0,
    stop_event: Optional[threading.Event] = None,
    progress_cb: Optional[Callable[[float, float, int], None]] = None,
    *,
    round_fn: Optional[Callable[[], ProbeRound]] = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Optional[Callable[[float], object]] = None,
    round_cb: Optional[Callable[[WatchUpdate], None]] = None,
    setup_fn: Optional[Callable[[], SetupTiming]] = None,
    setup_every: int = SETUP_EVERY_ROUNDS,
    setup_executor=None,
    load_fn: Optional[Callable[[threading.Event, float], BurstResult]] = None,
    load_start_s: float = LOAD_START_S,
    load_seconds: float = LOAD_SECONDS,
) -> WatchResult:
    """Run probe rounds every ``interval_s`` for ``duration_s`` seconds.

    ``progress_cb(elapsed_s, total_s, drops_so_far)`` and ``round_cb(WatchUpdate)``
    are called after each round, on the calling thread. ``round_fn``/``clock``/
    ``sleep`` are injectable for tests; by default real probes run against the
    auto-detected gateway and modem.

    With ``load_fn`` (the optional load test) a download burst of
    ``load_seconds`` starts ``load_start_s`` into the watch on its own thread;
    rounds inside that window are marked ``under_load``.

    Every ``setup_every`` rounds one connection is timed DNS → TCP → TLS →
    first byte (``setup_fn``, real by default) on a separate thread; a finished
    sample is reported with the next round. Injected ``round_fn`` without
    ``setup_fn`` takes no setup samples.
    """
    context: dict = {}
    pool: Optional[ThreadPoolExecutor] = None
    if round_fn is None:
        ctx = _resolve_context(gateway_ip, modem_host)
        context = dict(
            gateway_ip=ctx.gateway_ip, modem_host=ctx.modem_host, modem_port=ctx.modem_port,
            dns_server=ctx.dns_server, direct_dns_server=ctx.direct_dns_server,
            tcp_targets=tuple(ctx.tcp_targets),
            public_ping_target=ctx.probes.quick_ping_host,
            dns_name=ctx.probes.dns_name,
            web_url=ctx.probes.web_url,
        )
        pool = ThreadPoolExecutor(max_workers=_POOL_WORKERS, thread_name_prefix="LayerWatch")
        _pool = pool
        round_fn = lambda: _probe_round(ctx, _pool)  # noqa: E731
        if setup_fn is None:
            setup_fn = _setup_sampler(ctx)
    own_setup_executor = setup_fn is not None and setup_executor is None
    if own_setup_executor:
        setup_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="LayerWatchSetup")
    setup_timings: List[SetupTiming] = []
    pending: Optional[Future] = None
    load_stop = threading.Event()
    load_box: List[BurstResult] = []
    load_thread: Optional[threading.Thread] = None
    load_at: Optional[float] = None
    load_offsets: List[Tuple[ProbeRound, float]] = []   # rounds marked under load
    if sleep is None:
        sleep = stop_event.wait if stop_event is not None else time.sleep

    rounds: List[ProbeRound] = []
    stopped = False
    start = clock()
    try:
        while True:
            if stop_event is not None and stop_event.is_set():
                stopped = True
                break
            t_round = clock()
            if t_round - start >= duration_s:
                break
            if load_fn is not None and load_thread is None and t_round - start >= load_start_s:
                load_at = t_round - start
                _fn = load_fn

                def _run_load() -> None:
                    try:
                        load_box.append(_fn(load_stop, load_seconds))
                    except Exception:
                        log.debug("layer_watch: load burst failed", exc_info=True)
                load_thread = threading.Thread(target=_run_load, name="LayerWatchLoad", daemon=True)
                load_thread.start()
            r = round_fn()
            in_load = load_at is not None and load_at <= t_round - start < load_at + load_seconds
            r.under_load = in_load
            if in_load:
                load_offsets.append((r, t_round - start))
            rounds.append(r)
            finished_setup: Optional[SetupTiming] = None
            if pending is not None and pending.done():
                finished_setup = _collect_setup(pending, setup_timings)
                pending = None
            if setup_fn is not None and pending is None and (len(rounds) - 1) % setup_every == 0:
                pending = setup_executor.submit(setup_fn)
            if progress_cb is not None or round_cb is not None:
                episodes, untestable = analyse(rounds)
                elapsed = min(clock() - start, duration_s)
                if progress_cb is not None:
                    progress_cb(elapsed, duration_s, len(episodes))
                if round_cb is not None:
                    round_cb(WatchUpdate(
                        round=r,
                        layer=classify_round(r, untestable),
                        untestable=untestable,
                        elapsed_s=elapsed,
                        total_s=duration_s,
                        drops=len(episodes),
                        lost_syn_pct=_lost_syn_pct(rounds),
                        last_drop=episodes[-1] if episodes else None,
                        context=context,
                        setup=finished_setup,
                        load_active=in_load and load_thread is not None and load_thread.is_alive(),
                    ))
            wait = t_round + interval_s - clock()
            if wait > 0:
                sleep(wait)
    finally:
        # A sample still in flight is dropped, not collected: every kept sample
        # was reported in a round update, so the live card and the timeline agree.
        if pending is not None:
            pending.cancel()
        if own_setup_executor:
            setup_executor.shutdown(wait=False, cancel_futures=True)
        if load_thread is not None:
            if stopped:
                load_stop.set()
            load_thread.join(0.5 if stopped else load_seconds + 6.0)
            load_stop.set()
        if load_box and load_at is not None:
            # A burst that hit the data cap early covered fewer rounds than
            # the nominal window; the rest were idle.
            load_end = load_at + min(load_seconds, load_box[0].seconds)
            for marked, offset in load_offsets:
                marked.under_load = offset < load_end
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)
    return build_result(rounds, duration_s=duration_s, stopped_early=stopped,
                        setup_timings=setup_timings, load=load_box[0] if load_box else None,
                        **context)


def _collect_setup(fut: Future, out: List[SetupTiming]) -> Optional[SetupTiming]:
    try:
        t = fut.result(timeout=0)
    except Exception:
        # measure() reports failures in the sample itself; this is a crash in it.
        log.debug("layer_watch: setup sample raised", exc_info=True)
        return None
    out.append(t)
    return t

