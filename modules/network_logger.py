"""
Network Logger — long-term background connectivity monitor.

Pings a configurable list of hosts at a user-defined interval and writes
timestamped CSV log entries so the user can reconstruct the exact times
and duration of any outage, even days after the fact.

Optional per-cycle checks (each individually opt-in):
  • Jitter        — 3 pings per host, logs min/avg/max/jitter
  • DNS latency   — resolves the configured name via system DNS, logs ms
  • HTTP check    — GET the configured HTTP-check URL, logs status+ms
  • ARP watch     — snapshots IP→MAC table each cycle, alerts on changes
  • TCP connect   — opens a connection to 3 websites (port 443) each cycle;
                    catches "ping OK but nothing loads" (lost SYNs beyond the
                    router), which a ping-only log reports as healthy

Log format (CSV, columns depend on enabled options):
  timestamp, host, rtt_ms, status [, jitter_ms, dns_ms, http_status, http_ms, arp_event,
                                     tcp_ok, tcp_ms, tcp_lost]

Dataclasses, file reader, summary computation, and analysis engine live in
modules/network_log_writer.py (S20-6 sprint split).
"""

import csv
import logging
import socket
import statistics
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Dict, FrozenSet, List, Optional, Tuple

from modules.network_log_writer import (
    LogEntry, LogSummary, OutageSummary,
    AnalysisFinding,
    _log_path_for_session,
    load_log_file, list_log_files,
    _compute_summary, analyse_log,
)
from modules.probe_settings import DEFAULTS, ProbeSettings, load_probe_settings
from modules.utils_net import get_arp_snapshot, icmp_ping, parallel_map, tcp_probe

_log = logging.getLogger(__name__)

# Re-export all public names so existing callers continue to work.
__all__ = [
    "LogEntry", "LogSummary", "OutageSummary", "AnalysisFinding",
    "NetworkLogger", "load_log_file", "list_log_files", "analyse_log",
    "DEFAULT_TARGETS", "SLOW_THRESHOLD_MS",
]


# ── Default targets ───────────────────────────────────────────────────────────

DEFAULT_TARGETS = list(DEFAULTS.ping_hosts)
SLOW_THRESHOLD_MS = 150.0


# ── Internal helpers ──────────────────────────────────────────────────────────

def _ping_once(host: str) -> float:
    """Ping host once.  Returns RTT in ms or -1 on failure."""
    return icmp_ping(host, timeout=2.0)


def _ping_jitter(host: str, count: int = 3) -> Tuple[float, float]:
    """
    Ping `host` `count` times, return (avg_rtt_ms, jitter_ms).
    jitter_ms = standard deviation of successful samples.
    Returns (-1, -1) if all pings fail, and jitter -1 (not measured) with one answer.
    """
    import math
    rtts = [_ping_once(host) for _ in range(count)]
    good = [r for r in rtts if r >= 0]
    if not good:
        return -1.0, -1.0
    avg = sum(good) / len(good)
    if len(good) < 2:
        return avg, -1.0   # one sample has no variation; 0.0 claimed a perfect line
    variance = sum((r - avg) ** 2 for r in good) / (len(good) - 1)
    return avg, math.sqrt(variance)


def _dns_latency_system(domain: Optional[str] = None) -> float:
    """Measure system DNS resolution latency in ms. Returns -1 on failure."""
    try:
        t0 = time.perf_counter()   # monotonic ticks every ~15.6 ms on Windows
        socket.getaddrinfo(domain or load_probe_settings().dns_name, None)
        return (time.perf_counter() - t0) * 1000
    except Exception:
        return -1.0


def _http_check_204(url: Optional[str] = None) -> Tuple[int, float]:
    """
    GET the configured HTTP endpoint. Returns (status_code, latency_ms).
    """
    url = url or load_probe_settings().logger_http_url
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "NetSentinel/2.0"}
        )
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=5) as resp:
            resp.read(512)
            return resp.status, (time.perf_counter() - t0) * 1000
    except urllib.error.HTTPError as exc:
        return exc.code, -1.0
    except Exception:
        return 0, -1.0


def _resolve_targets(hosts: Optional[Tuple[str, ...]] = None) -> List[str]:
    """The connection watch's TCP targets, resolved once per cycle (IPv4)."""
    out: List[str] = []
    for host in hosts or load_probe_settings().tcp_hosts:
        try:
            out.append(str(socket.getaddrinfo(host, 443, socket.AF_INET)[0][4][0]))
        except OSError:
            out.append(host)     # unresolvable — tcp_probe reports the failure
    return out


def _tcp_check(hosts: Optional[Tuple[str, ...]] = None) -> Tuple[bool, float, int]:
    """(majority connected, median connect ms or -1, connects that lost a SYN or failed).

    Same rule as the connection watch's TCP rung: a majority of sites on port 443
    must connect within 3 s; a connect taking ~1 s or more needed a SYN retry.
    """
    from modules.layer_watch import SYN_RETRY_MS, TCP_TIMEOUT_S
    results = parallel_map(lambda addr: tcp_probe(addr, 443, timeout=TCP_TIMEOUT_S),
                           _resolve_targets(hosts), workers=3)
    good = [ms for ok, ms, _err in results if ok]
    lost = sum(1 for ok, ms, _err in results if not ok or ms >= SYN_RETRY_MS)
    median = float(statistics.median(good)) if good else -1.0
    return len(good) * 2 > len(results), median, lost


def _get_arp_snapshot() -> Dict[str, str]:
    """Return {ip: mac} from the current ARP table."""
    return get_arp_snapshot()


class NetworkLogger:
    """
    Long-term background ping logger with optional per-cycle extras.

    Options (all default OFF except ping):
        enable_jitter  — ping each host 3× per cycle, compute jitter (stddev)
        enable_dns     — measure system DNS resolution latency each cycle
        enable_http    — HTTP GET /generate_204 each cycle (captive portal check)
        enable_arp     — snapshot ARP table each cycle; alert on new/changed entries
        enable_tcp     — open a TCP connection to 3 websites each cycle (lost SYNs)
        rotation_hours — start a new CSV file after this many hours (0 = no rotation,
                         default 12).
    """

    def __init__(
        self,
        interval_s: int = 60,
        targets: Optional[List[str]] = None,
        log_path: Optional[Path] = None,
        slow_threshold_ms: float = SLOW_THRESHOLD_MS,
        enable_jitter: bool = False,
        enable_dns: bool = False,
        enable_http: bool = False,
        enable_arp: bool = False,
        rotation_hours: int = 12,
        enable_tcp: bool = False,
        probes: Optional[ProbeSettings] = None,
        evidence_fn: Optional[Callable[[], FrozenSet[str]]] = None,
    ):
        # Probe Targets audit B2: called once in a cycle where every target failed, to
        # tell blocked test addresses from an outage (probe_reachability.internet_evidence;
        # passed only when experimental/probe_reachability_hint is on).
        self._evidence_fn = evidence_fn
        self.interval_s = interval_s
        self.probes = probes or load_probe_settings()
        self.targets = targets or list(self.probes.ping_hosts)
        self.log_path = log_path or _log_path_for_session()
        self.slow_threshold_ms = slow_threshold_ms
        self.enable_jitter = enable_jitter
        self.enable_dns = enable_dns
        self.enable_http = enable_http
        self.enable_arp = enable_arp
        self.enable_tcp = enable_tcp
        self.rotation_hours = rotation_hours

        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._entries: List[LogEntry] = []
        self._lock = threading.Lock()
        self._on_entry: Optional[Callable[[LogEntry], None]] = None
        self._on_rotate: Optional[Callable[[Path, int], None]] = None
        self._on_dns: Optional[Callable[[float], None]] = None
        self._arp_baseline: Dict[str, str] = {}
        self._file_start_time: float = 0.0
        self._segment: int = 1

    def _build_headers(self) -> List[str]:
        headers = ["timestamp", "host", "rtt_ms", "status"]
        if self.enable_jitter:
            headers.append("jitter_ms")
        if self.enable_dns:
            headers.append("dns_ms")
        if self.enable_http:
            headers += ["http_status", "http_ms"]
        if self.enable_arp:
            headers.append("arp_event")
        if self.enable_tcp:
            headers += ["tcp_ok", "tcp_ms", "tcp_lost"]
        return headers

    def _maybe_rotate(self) -> None:
        if not self.rotation_hours or not self._file_start_time:
            return
        if time.time() - self._file_start_time < self.rotation_hours * 3600:
            return
        new_path = _log_path_for_session()
        with open(new_path, "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerow(self._build_headers())
        self.log_path = new_path
        self._file_start_time = time.time()
        self._segment += 1
        if self._on_rotate:
            try:
                self._on_rotate(new_path, self._segment)
            except Exception:
                pass  # non-fatal

    def start(
        self,
        on_entry: Optional[Callable[[LogEntry], None]] = None,
        on_rotate: Optional[Callable[[Path, int], None]] = None,
        on_dns: Optional[Callable[[float], None]] = None,
    ):
        """Start the logging loop in a background thread.

        on_dns — called once per cycle with the measured DNS latency in ms
        (-1.0 on failure), **regardless of `enable_dns`**. That flag gates what
        gets logged and displayed; it must not gate whether the alert engine
        gets to see the measurement (Signal Quality Phase 4 C5).
        """
        self._on_entry = on_entry
        self._on_rotate = on_rotate
        self._on_dns = on_dns
        self._stop_event.clear()
        self._segment = 1
        self._file_start_time = time.time()
        with open(self.log_path, "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerow(self._build_headers())
        if self.enable_arp:
            self._arp_baseline = _get_arp_snapshot()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="NetLogger")
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=max(self.interval_s + 5, 10))

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def log_file(self) -> Path:
        return self.log_path

    # ── Main loop ─────────────────────────────────────────────────────────────

    def _loop(self):
        while not self._stop_event.is_set():
            self._maybe_rotate()
            cycle_start = time.monotonic()

            dns_ms: float = -1.0
            http_status: int = -1
            http_ms: float = -1.0
            arp_event: str = ""
            tcp_ok: int = -1
            tcp_ms: float = -1.0
            tcp_lost: int = -1

            # Measured every cycle, not only when enable_dns is set. The
            # checkbox governs the CSV column and the live table; DNS_LATENCY
            # alerting gets its own channel via _on_dns, so an opt-in *logging*
            # toggle cannot silently disable an unrelated *alert* (the C2 defect
            # shape). entry.dns_ms stays gated exactly as before — it has five
            # display consumers, one of which raises a Lab Mode live challenge.
            if not self._stop_event.is_set():
                probe_ms = _dns_latency_system(self.probes.dns_name)
                if self._on_dns:
                    try:
                        self._on_dns(probe_ms)
                    except Exception:
                        pass  # non-fatal — a downstream slot must not kill the loop
                if self.enable_dns:
                    dns_ms = probe_ms

            if self.enable_http and not self._stop_event.is_set():
                http_status, http_ms = _http_check_204(self.probes.logger_http_url)

            if self.enable_tcp and not self._stop_event.is_set():
                _ok, tcp_ms, tcp_lost = _tcp_check(self.probes.tcp_hosts)
                tcp_ok = 1 if _ok else 0

            if self.enable_arp and not self._stop_event.is_set():
                current_arp = _get_arp_snapshot()
                events = []
                for ip, mac in current_arp.items():
                    if ip not in self._arp_baseline:
                        events.append(f"NEW {ip}={mac}")
                    elif self._arp_baseline[ip] != mac:
                        events.append(f"CHANGED {ip} {self._arp_baseline[ip]}->{mac}")
                self._arp_baseline = current_arp
                arp_event = " | ".join(events)

            cycle_entries: List[LogEntry] = []
            for host in self.targets:
                if self._stop_event.is_set():
                    break

                ts = time.strftime("%Y-%m-%dT%H:%M:%S")

                if self.enable_jitter:
                    rtt, jitter = _ping_jitter(host, count=3)
                else:
                    rtt = _ping_once(host)
                    jitter = -1.0

                if rtt < 0:
                    status = "FAIL"
                elif rtt > self.slow_threshold_ms:
                    status = "SLOW"
                else:
                    status = "OK"

                entry = LogEntry(
                    timestamp=ts, host=host, rtt_ms=rtt, status=status,
                    jitter_ms=jitter, dns_ms=dns_ms,
                    http_status=http_status, http_ms=http_ms,
                    arp_event=arp_event,
                    tcp_ok=tcp_ok, tcp_ms=tcp_ms, tcp_lost=tcp_lost,
                )

                row = [ts, host, f"{rtt:.1f}" if rtt >= 0 else "-1", status]
                if self.enable_jitter:
                    row.append(f"{jitter:.1f}" if jitter >= 0 else "")
                if self.enable_dns:
                    row.append(f"{dns_ms:.1f}" if dns_ms >= 0 else "")
                if self.enable_http:
                    row += [str(http_status) if http_status >= 0 else "",
                            f"{http_ms:.1f}" if http_ms >= 0 else ""]
                if self.enable_arp:
                    row.append(arp_event)
                if self.enable_tcp:
                    row += [str(tcp_ok) if tcp_ok >= 0 else "",
                            f"{tcp_ms:.1f}" if tcp_ms >= 0 else "",
                            str(tcp_lost) if tcp_lost >= 0 else ""]

                with open(self.log_path, "a", newline="", encoding="utf-8-sig") as f:
                    csv.writer(f).writerow(row)

                with self._lock:
                    self._entries.append(entry)
                cycle_entries.append(entry)

                if self._on_entry:
                    try:
                        self._on_entry(entry)
                    except Exception:
                        pass  # non-fatal

                # DNS/HTTP/ARP/TCP are cycle-level — only emit for first host
                dns_ms = -1.0
                http_status = -1
                http_ms = -1.0
                arp_event = ""
                tcp_ok, tcp_ms, tcp_lost = -1, -1.0, -1

            if (self._evidence_fn is not None and cycle_entries
                    and all(e.status == "FAIL" for e in cycle_entries)
                    and not self._stop_event.is_set()):
                try:
                    kinds = self._evidence_fn()
                except Exception:
                    kinds = frozenset()  # a check that cannot run proves nothing
                    _log.debug("network_logger: evidence check failed", exc_info=True)
                with self._lock:
                    cycle_entries[0].evidence = ",".join(sorted(kinds))

            elapsed = time.monotonic() - cycle_start
            remaining = self.interval_s - elapsed
            if remaining > 0:
                self._stop_event.wait(remaining)

    def get_summary(self) -> LogSummary:
        with self._lock:
            entries = list(self._entries)
        return _compute_summary(entries, str(self.log_path))
