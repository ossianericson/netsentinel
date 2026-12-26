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

import contextlib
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
    LogEntry, LogState, LogSummary, OutageSummary,
    AnalysisFinding,
    _log_path_for_session, append_rows, first_row,
    load_log_file, list_log_files,
    _compute_summary, analyse_log,
)
from modules.probe_settings import DEFAULTS, ProbeSettings, load_probe_settings
from modules.utils_net import get_arp_snapshot, icmp_ping, parallel_map, tcp_probe

_log = logging.getLogger(__name__)

# Re-export all public names so existing callers continue to work.
__all__ = [
    "LogEntry", "LogState", "LogSummary", "OutageSummary", "AnalysisFinding",
    "NetworkLogger", "load_log_file", "list_log_files", "analyse_log",
    "DEFAULT_TARGETS", "SLOW_THRESHOLD_MS",
]


# ── Default targets ───────────────────────────────────────────────────────────

DEFAULT_TARGETS = list(DEFAULTS.ping_hosts)
SLOW_THRESHOLD_MS = 150.0

# Excel lets nobody write to a file that it shows. Results wait for it; when it takes longer than
# this, the log goes on in a new file, so that a power cut costs minutes and not a day.
NEW_FILE_AFTER_S = 300.0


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

    It goes on until it is stopped. A row that the file does not take stays in memory and is tried
    again, and a round that goes wrong is followed by the next one.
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
        self._on_state: Optional[Callable[[LogState], None]] = None
        self._arp_baseline: Dict[str, str] = {}
        self._file_start_time: float = 0.0
        self._segment: int = 1
        # Only the logger's own thread touches these while it runs.
        self._waiting: List[List[str]] = []             # rows that are not in a file yet
        self._waiting_since: Optional[float] = None
        self._waiting_rounds: int = 0
        self._file_error: Optional[OSError] = None
        self._wanted: Optional[Path] = None             # see go_on_in()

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

    # ── The file ──────────────────────────────────────────────────────────────

    def _use_file(self, path: Path) -> None:
        """Make *path* the log. One that is there is never emptied: with these columns it goes on, with
        others a new one starts beside it. OSError when that cannot be made."""
        headers = self._build_headers()
        found = first_row(path)
        if found is not None and found != headers:
            path, found = _log_path_for_session(path.parent), None
        if found is None:
            append_rows(path, headers, self._waiting)
            self._waiting.clear()
            self._waiting_since = None
        self.log_path = path
        self._file_start_time = time.time()
        self._save()        # one that was there takes what waited for the file before

    def _change_file(self, path: Path) -> bool:
        """The same while it runs. A file that cannot be made is no reason to end: the old one stays."""
        try:
            self._use_file(path)
        except OSError as exc:
            self._file_error = exc
            _log.warning("Network logger: could not start %s, going on with %s", path, self.log_path, exc_info=True)
            return False
        return True

    def go_on_in(self, path: Path) -> None:
        """From the next round on write to *path*, such as the file of a new day."""
        self._wanted = path

    def _maybe_rotate(self) -> None:
        path = self._wanted
        if path is None:
            if not self.rotation_hours or not self._file_start_time:
                return
            if time.time() - self._file_start_time < self.rotation_hours * 3600:
                return
            path = _log_path_for_session(self.log_path.parent)
        if not self._change_file(path):
            return
        self._wanted = None
        self._segment += 1
        if self._on_rotate:
            try:
                self._on_rotate(self.log_path, self._segment)
            except Exception:
                pass  # non-fatal

    def _save(self) -> None:
        """Write the rows that wait. What the file does not take now stays for the next try."""
        if not self._waiting:
            return
        try:
            append_rows(self.log_path, self._build_headers(), self._waiting)
        except OSError as exc:
            self._file_error = exc
            if self._waiting_since is None:
                self._waiting_since = time.monotonic()
                _log.info("Network logger: %s takes no rows for now: %s", self.log_path, exc)
            if isinstance(exc, FileNotFoundError):       # somebody tidied the folder away
                with contextlib.suppress(OSError):
                    self.log_path.parent.mkdir(parents=True, exist_ok=True)
            return
        self._waiting.clear()
        self._waiting_since = None

    def _settle(self, ended: bool = False) -> None:
        """After each round, and at the end: rows that wait for long go into a new file, and whoever
        shows the logger hears about it. A file that is busy for one round is not worth a word."""
        if ended:
            self._save()
        if not self._waiting:
            if self._waiting_rounds > 1 and not ended:
                self._tell(LogState(self.log_path))
            self._waiting_rounds = 0
            return
        self._waiting_rounds += 1
        left, stuck = self.log_path, False
        if ended or time.monotonic() - (self._waiting_since or 0.0) >= NEW_FILE_AFTER_S:
            reason = self._file_error
            if self._change_file(_log_path_for_session(left.parent)):
                self._waiting_rounds = 0
                self._tell(LogState(self.log_path, left=left, error=reason, ended=ended))
                return
            stuck = True
        if stuck or self._waiting_rounds > 1:
            self._tell(LogState(self.log_path, waiting=len(self._waiting), error=self._file_error,
                                         stuck=stuck, ended=ended))

    def _tell(self, state: LogState) -> None:
        _log.info("Network logger: %s", state.text())
        if self._on_state:
            try:
                self._on_state(state)
            except Exception:
                _log.debug("network_logger: on_state failed", exc_info=True)  # showing it must not end it

    def start(
        self,
        on_entry: Optional[Callable[[LogEntry], None]] = None,
        on_rotate: Optional[Callable[[Path, int], None]] = None,
        on_dns: Optional[Callable[[float], None]] = None,
        on_state: Optional[Callable[[LogState], None]] = None,
    ):
        """Start the logging loop in a background thread. OSError when there can be no log file.

        on_dns — called once per cycle with the measured DNS latency in ms
        (-1.0 on failure), **regardless of `enable_dns`**. That flag gates what
        gets logged and displayed; it must not gate whether the alert engine
        gets to see the measurement (Signal Quality Phase 4 C5).

        on_state — called when something keeps it from recording for more than a round, and once it is over.
        """
        self._on_entry = on_entry
        self._on_rotate = on_rotate
        self._on_dns = on_dns
        self._on_state = on_state
        self._stop_event.clear()
        self._segment = 1
        self._use_file(self.log_path)
        if self.enable_arp:
            self._arp_baseline = _get_arp_snapshot()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="NetLogger")
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=max(self.interval_s + 5, 10))

    def wait(self) -> bool:
        """Until the thread has ended. False when nobody had asked it to."""
        if self._thread:
            self._thread.join()
        return self._stop_event.is_set()

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def log_file(self) -> Path:
        return self.log_path

    # ── Main loop ─────────────────────────────────────────────────────────────

    def _loop(self):
        failed = 0
        while not self._stop_event.is_set():
            cycle_start = time.monotonic()
            try:
                self._maybe_rotate()
                self._round()
                self._settle()
                if failed > 1:
                    self._tell(LogState(self.log_path, failed=failed))
                failed = 0
            except Exception as exc:
                failed += 1
                _log.warning("Network logger: a round failed, %d in a row", failed, exc_info=True)
                if failed > 1:
                    self._tell(LogState(self.log_path, failed=failed, error=exc))
            self._stop_event.wait(max(0.0, self.interval_s - (time.monotonic() - cycle_start)))
        self._settle(ended=True)

    def _round(self) -> None:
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

            self._waiting.append(row)
            self._save()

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

    def get_summary(self) -> LogSummary:
        with self._lock:
            entries = list(self._entries)
        return _compute_summary(entries, str(self.log_path))
