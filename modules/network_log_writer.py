"""
Network log dataclasses, file reader, summary computation, and analysis engine.

Extracted from modules/network_logger.py (S20-6 sprint split).
All public names remain importable from modules.network_logger for
backwards compatibility via re-exports in that module.
"""

import contextlib
import csv
import datetime
import logging
import os
import statistics
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence, Set

from modules.app_paths import user_folder

_log = logging.getLogger(__name__)


# ── Data structures ───────────────────────────────────────────────────────────

@dataclass
class LogEntry:
    timestamp: str
    host: str
    rtt_ms: float          # -1 = unreachable
    status: str            # OK / SLOW / FAIL
    jitter_ms: float = -1.0
    dns_ms: float = -1.0
    http_status: int = -1
    http_ms: float = -1.0
    arp_event: str = ""
    tcp_ok: int = -1       # 1 / 0 = TCP check passed / failed this cycle; -1 = not run
    tcp_ms: float = -1.0
    tcp_lost: int = -1     # connects (of 3) that lost a SYN or failed; -1 = not run
    # Comma-joined probe_reachability evidence kinds, set on a cycle's first entry when
    # every target failed (NetworkLogger evidence_fn); in memory only, not in the CSV.
    evidence: str = ""


@dataclass
class OutageSummary:
    host: str
    start: str
    end: str
    duration_s: float
    peak_latency_ms: float
    consecutive_fails: int


@dataclass
class LogSummary:
    entries: List[LogEntry] = field(default_factory=list)
    outages: List[OutageSummary] = field(default_factory=list)
    arp_events: List[str] = field(default_factory=list)
    total_pings: int = 0
    failed_pings: int = 0
    slow_pings: int = 0
    avg_rtt_ms: float = 0.0
    avg_jitter_ms: float = 0.0
    avg_dns_ms: float = 0.0
    uptime_pct: float = 100.0
    log_path: str = ""


@dataclass(frozen=True)
class LogState:
    """What keeps the logger from recording, in words for whoever shows it. Told when it lasts for more
    than a round, and once it is over."""
    path: Path                              # the file in use now
    waiting: int = 0                        # results that the file does not take for now
    left: Optional[Path] = None             # the file that did not take them, so that *path* was started
    stuck: bool = False                     # a new file cannot be made either
    failed: int = 0                         # rounds in a row in which nothing could be measured
    error: Optional[Exception] = None       # what stands in the way; None: it is over
    ended: bool = False                     # the logger has stopped

    @property
    def not_recording(self) -> bool:
        """Results are being lost, or only in memory with no end in sight."""
        return not self.ended and self.error is not None and (self.stuck or self.failed > 0)

    def cause(self) -> str:
        """Why nothing is recorded, for a place that is not painted again each round: no numbers."""
        from modules.error_text import explain
        what = ("Its last checks failed." if self.failed
                else "No log file can be written, so the results are only in memory.")
        return what if self.error is None else f"{what} {explain(self.error).why}"

    def text(self) -> str:
        from modules.error_text import explain
        locked = isinstance(self.error, PermissionError)     # it could be written a moment ago
        why = "" if self.error is None else explain(self.error).why
        some, are = ("1 result", "is") if self.waiting == 1 else (f"{self.waiting} results", "are")
        if self.ended:
            if self.waiting:
                return f"Logger stopped. {some} could not be saved, because no file could be written. {why}"
            if self.left:
                return (f"Logger stopped. {self.left.name} could not be written, so the last results "
                        f"are in {self.path.name}.")
            return "Logger stopped."
        if self.failed:
            if self.error is None:
                return f"Measuring again. {self.failed} rounds are missing in the log."
            return f"The last {self.failed} rounds could not be measured. {why} It keeps trying."
        if self.stuck:
            return f"No log file can be written. {why} {some} {are} kept in memory, and it keeps trying."
        if self.waiting:
            reason = f"{self.path.name} is open in another program." if locked else why
            return f"{reason} {some} {are} kept, and written as soon as the file is free."
        if self.left:
            reason = "is still open in another program" if locked else "could not be written any more"
            return f"{self.left.name} {reason}, so the log goes on in {self.path.name}. Nothing was lost."
        return f"Logging to {self.path.name} again. Nothing was lost."


# ── Files ─────────────────────────────────────────────────────────────────────

def _default_log_dir() -> Path:
    """Return the directory where log files are stored (~/Documents/NetSentinel/logs)."""
    docs = user_folder("Documents") / "NetSentinel" / "logs"
    docs.mkdir(parents=True, exist_ok=True)
    return docs


def _log_path_for_session(folder: Optional[Path] = None) -> Path:
    """The name of a new log file, by default in Documents. Never one that is there already."""
    folder = folder or _default_log_dir()
    name = f"netlog_{time.strftime('%Y%m%d_%H%M%S')}"
    path, n = folder / f"{name}.csv", 2
    while path.exists():
        path, n = folder / f"{name}_{n}.csv", n + 1
    return path


def first_row(path: Path) -> Optional[List[str]]:
    """The columns of a log file. None: there is no file, or it is empty. []: this is not ours to go on in."""
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            return next(csv.reader(f), None)
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError, csv.Error) as exc:
        _log.info("could not read the columns of %s: %s", path, exc)
        return []


def append_rows(path: Path, headers: Sequence[str], rows: Sequence[Sequence[str]]) -> None:
    """Add *rows* to the log file, with the header first in a new one. All of them, or OSError and none:
    a full disk takes half a row and then says so."""
    size = path.stat().st_size if path.exists() else 0
    cut_off = False
    if size:
        with open(path, "rb") as f:
            f.seek(-1, os.SEEK_END)
            cut_off = f.read(1) != b"\n"        # the PC lost power in the middle of a row
    try:
        with open(path, "a", newline="", encoding="utf-8-sig") as f:
            out = csv.writer(f)
            if not size:
                out.writerow(headers)
            elif cut_off:
                f.write("\r\n")
            out.writerows(rows)
    except OSError:
        with contextlib.suppress(OSError):
            if not size:
                path.unlink()
            elif path.stat().st_size > size:
                os.truncate(path, size)
        raise


# ── Log file reader ───────────────────────────────────────────────────────────

def load_log_file(path: Path) -> LogSummary:
    """Load and summarise an existing CSV log file."""
    entries: List[LogEntry] = []
    try:
        # utf-8-sig reads files with and without the BOM the logger writes for Excel.
        with open(path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    rtt = float(row.get("rtt_ms", "-1") or "-1")
                    entries.append(LogEntry(
                        timestamp=row.get("timestamp", ""),
                        host=row.get("host", "?"),
                        rtt_ms=rtt,
                        status=row.get("status", "UNKNOWN"),
                        jitter_ms=float(row.get("jitter_ms", "-1") or "-1"),
                        dns_ms=float(row.get("dns_ms", "-1") or "-1"),
                        http_status=int(row.get("http_status", "-1") or "-1"),
                        http_ms=float(row.get("http_ms", "-1") or "-1"),
                        arp_event=row.get("arp_event", ""),
                        tcp_ok=int(row.get("tcp_ok", "-1") or "-1"),
                        tcp_ms=float(row.get("tcp_ms", "-1") or "-1"),
                        tcp_lost=int(row.get("tcp_lost", "-1") or "-1"),
                    ))
                except (ValueError, KeyError):
                    continue
    except Exception as exc:
        _log.debug("could not read log file %s: %s", path, exc)
    return _compute_summary(entries, str(path))


def list_log_files() -> List[Path]:
    """Return sorted list of all log files, newest first."""
    return sorted(_default_log_dir().glob("netlog_*.csv"), reverse=True)


# ── Time helpers ──────────────────────────────────────────────────────────────

_DEFAULT_INTERVAL_S = 60.0
# One lost ping is packet loss, not an outage: it still lowers the uptime figure, but an
# outage takes two misses in a row (owner decision, 2026-12-21).
MIN_OUTAGE_FAILS = 2


def _parse_ts(text: str) -> Optional[datetime.datetime]:
    try:
        return datetime.datetime.fromisoformat(text)
    except (TypeError, ValueError):
        _log.debug("bad timestamp %r", text)
        return None


def _sample_lengths(times: List[Optional[datetime.datetime]]) -> List[float]:
    """Seconds each sample stands for: the time to the next one, at most 2 usual intervals.

    The cap keeps time nobody measured (the PC asleep, the logger paused, a clock change)
    out of an outage. The usual interval is the median: one night asleep pulled the mean
    from 60 s to minutes and stretched every outage in the log with it.
    """
    gaps = [
        (b - a).total_seconds() if a and b else None
        for a, b in zip(times, times[1:])
    ]
    usual = statistics.median([g for g in gaps if g and g > 0] or [_DEFAULT_INTERVAL_S])
    return [usual if g is None or g <= 0 else min(g, 2 * usual) for g in gaps + [None]]


@dataclass
class Incident:
    """One interruption, however many monitored hosts it hit."""
    start: Optional[datetime.datetime]
    duration_s: float
    hosts: Set[str]


def merge_outages(outages: Sequence[OutageSummary]) -> List[Incident]:
    """Join the per-host outages that overlap in time, oldest first.

    One router restart takes every target down at once; counted per host, it read as
    three outages and three times the downtime.
    """
    timed = [(_parse_ts(o.start), o) for o in outages]
    merged = [Incident(None, o.duration_s, {o.host}) for start, o in timed if start is None]
    dated = sorted(((start, o) for start, o in timed if start is not None), key=lambda t: t[0])
    current: Optional[Incident] = None
    for start, o in dated:
        if current is not None and current.start is not None:
            offset = (start - current.start).total_seconds()
            # The same host alone failing twice answered in between: two outages.
            if offset < current.duration_s and current.hosts != {o.host}:
                current.duration_s = max(current.duration_s, offset + o.duration_s)
                current.hosts.add(o.host)
                continue
        current = Incident(start, o.duration_s, {o.host})
        merged.append(current)
    return merged


def format_uptime(pct: Optional[float]) -> str:
    """"99.9%", never rounded up to "100.0%" when something was missed."""
    if pct is None:
        return "—"
    return f"{99.9 if 99.9 < pct < 100 else pct:.1f}%"


# ── Summary computation ───────────────────────────────────────────────────────

def _compute_summary(entries: List[LogEntry], log_path: str) -> LogSummary:
    from itertools import groupby

    summary = LogSummary(entries=entries, log_path=log_path)
    if not entries:
        return summary

    summary.total_pings = len(entries)
    summary.failed_pings = sum(1 for e in entries if e.status == "FAIL")
    summary.slow_pings = sum(1 for e in entries if e.status == "SLOW")

    good_rtts = [e.rtt_ms for e in entries if e.rtt_ms >= 0]
    summary.avg_rtt_ms = sum(good_rtts) / len(good_rtts) if good_rtts else 0.0

    good_jitter = [e.jitter_ms for e in entries if e.jitter_ms >= 0]
    summary.avg_jitter_ms = sum(good_jitter) / len(good_jitter) if good_jitter else 0.0

    good_dns = [e.dns_ms for e in entries if e.dns_ms >= 0]
    summary.avg_dns_ms = sum(good_dns) / len(good_dns) if good_dns else 0.0

    ok_count = summary.total_pings - summary.failed_pings
    summary.uptime_pct = (ok_count / summary.total_pings * 100) if summary.total_pings else 100.0

    summary.arp_events = [
        f"{e.timestamp}  {e.arp_event}"
        for e in entries if e.arp_event
    ]

    hosts = sorted(h for h in set(e.host for e in entries) if h is not None)
    for host in hosts:
        host_entries = [e for e in entries if e.host == host]
        times = [_parse_ts(e.timestamp) for e in host_entries]
        lengths = _sample_lengths(times)
        index = 0
        for is_fail, group in groupby(host_entries, key=lambda e: e.status == "FAIL"):
            group_list = list(group)
            start, index = index, index + len(group_list)
            if not is_fail or len(group_list) < MIN_OUTAGE_FAILS:
                continue
            summary.outages.append(OutageSummary(
                host=host,
                start=group_list[0].timestamp,
                end=group_list[-1].timestamp,
                duration_s=sum(lengths[start:index]),
                peak_latency_ms=max((e.rtt_ms for e in group_list if e.rtt_ms >= 0), default=0.0),
                consecutive_fails=len(group_list),
            ))

    return summary


# ── Automatic log analysis ────────────────────────────────────────────────────

_TCP_CONNECTS_PER_CYCLE = 3
_TCP_LOST_WARN_PCT = 10.0
_DNS_WARN_MS = 50.0
_LOSS_WARN_SHARE = 0.02
_DNS_INFO_MS = 30.0


def _tcp_findings(entries: List[LogEntry]) -> List["AnalysisFinding"]:
    """'Ping OK, TCP failing' — new connections cut beyond the router."""
    tested = [e for e in entries if e.tcp_ok >= 0]
    if not tested:
        return []
    lost = sum(max(e.tcp_lost, 0) for e in tested)
    lost_pct = 100.0 * lost / (_TCP_CONNECTS_PER_CYCLE * len(tested))
    rate = (f"{lost_pct:.0f}% of connections lost their first packet (SYN) or did not connect "
            f"({lost} of {_TCP_CONNECTS_PER_CYCLE * len(tested)}).")
    failing = [e for e in tested if e.tcp_ok == 0 and e.status != "FAIL"]
    if len(failing) >= 2 and len(failing) / len(tested) >= 0.05:
        when = ", ".join(e.timestamp[11:19] or e.timestamp for e in failing[:8])
        more = f" …and {len(failing) - 8} more" if len(failing) > 8 else ""
        return [AnalysisFinding(
            severity="HIGH", category="TCP",
            title=f"Ping OK but new connections failing — {len(failing)} of {len(tested)} checks",
            detail=(f"Ping answered, yet most new connections to websites failed at: {when}{more}. "
                    f"{rate} A ping-only check calls this line healthy; it usually means the "
                    "mobile radio link or the ISP is dropping connections. Run What's Wrong? → "
                    "'My connection keeps dropping' while it happens for the layer-by-layer view."),
        )]
    if lost_pct >= _TCP_LOST_WARN_PCT:
        return [AnalysisFinding(
            severity="WARN", category="TCP",
            title=f"{lost_pct:.0f}% of new connections lost their first packet",
            detail=(f"{rate} Each one connects about a second late, so pages feel sluggish even "
                    "when ping looks fine — often the early stage of connections being cut "
                    "beyond the router."),
        )]
    return []


@dataclass
class AnalysisFinding:
    severity: str   # "HIGH" / "WARN" / "INFO"
    category: str   # "Outages" / "Latency" / "DNS" / "Jitter" / "ARP" / "Pattern" / "Clean"
    title: str
    detail: str


def analyse_log(summary: LogSummary) -> List[AnalysisFinding]:
    """
    Inspect a LogSummary and return plain-English diagnostic findings sorted
    by severity (HIGH first).  Always returns at least one INFO finding.
    """
    findings: List[AnalysisFinding] = []
    incidents = merge_outages(summary.outages)
    n_out = len(incidents)
    starts = [i.start for i in incidents if i.start is not None]

    if n_out > 0:
        total_s = sum(i.duration_s for i in incidents)
        longest_s = max(i.duration_s for i in incidents)
        sev = "HIGH" if n_out >= 5 or summary.uptime_pct < 95 else "WARN"
        findings.append(AnalysisFinding(
            severity=sev, category="Outages",
            title=f"{n_out} outage(s) — {format_uptime(summary.uptime_pct)} uptime",
            detail=(
                f"Total downtime: {total_s / 60:.1f} min.  "
                f"Longest single outage: {longest_s / 60:.1f} min."
            ),
        ))

    if n_out >= 2 and starts:
        buckets = Counter((s.hour // 3) * 3 for s in starts)
        peak_start, peak_count = buckets.most_common(1)[0]
        if peak_count / n_out >= 0.5:
            findings.append(AnalysisFinding(
                severity="WARN", category="Pattern",
                title=f"Outages concentrated {peak_start:02d}:00–{peak_start+3:02d}:00",
                detail=(
                    f"{peak_count}/{n_out} outages occurred in this 3-hour window.  "
                    "Possible ISP maintenance window or a scheduled task causing traffic disruption."
                ),
            ))

    # Losses too short to be outages must not vanish: a line that drops every tenth ping
    # has no outage at all.
    single = summary.failed_pings - sum(o.consecutive_fails for o in summary.outages)
    if summary.total_pings and single / summary.total_pings >= _LOSS_WARN_SHARE:
        findings.append(AnalysisFinding(
            severity="WARN", category="Loss",
            title=f"{100 * single / summary.total_pings:.1f}% of pings lost one at a time",
            detail=(
                f"{single} of {summary.total_pings} pings got no answer although the one before and "
                "after did.  Often Wi-Fi interference or a busy line; calls and games notice it first."
            ),
        ))

    tracked_hosts = {e.host for e in summary.entries}
    shared = sum(1 for i in incidents if i.hosts >= tracked_hosts)
    if len(tracked_hosts) > 1 and shared:
        findings.append(AnalysisFinding(
            severity="WARN", category="Outages",
            title="All monitored hosts affected simultaneously",
            detail=(
                f"In {shared} of {n_out} outage(s) every tracked host failed at the same time.  "
                "Points to an upstream ISP issue or gateway restart rather than a per-host routing problem."
            ),
        ))

    if len(starts) >= 3:
        gaps = [(b - a).total_seconds() for a, b in zip(starts, starts[1:])]
        mean_gap = statistics.mean(gaps)
        stdev_gap = statistics.stdev(gaps)
        if mean_gap > 60 and stdev_gap < mean_gap * 0.25:
            findings.append(AnalysisFinding(
                severity="WARN", category="Pattern",
                title=f"Outages recurring every ~{mean_gap / 60:.0f} minutes",
                detail=(
                    f"Gap between outages: {mean_gap / 60:.0f} min ± {stdev_gap / 60:.0f} min.  "
                    "Possible causes: STP reconvergence cycle, DHCP renewal loop, or a device rebooting on schedule."
                ),
            ))

    if summary.avg_dns_ms > 0 and summary.avg_rtt_ms > 0:
        ratio = summary.avg_dns_ms / summary.avg_rtt_ms
        # A ratio alone is not evidence: 20 ms DNS is fast, even beside a 3 ms ping.
        if ratio > 5 and summary.avg_dns_ms >= _DNS_WARN_MS:
            findings.append(AnalysisFinding(
                severity="WARN", category="DNS",
                title=f"DNS latency is {ratio:.0f}× the ping RTT",
                detail=(
                    f"Avg DNS: {summary.avg_dns_ms:.0f} ms  vs  avg RTT: {summary.avg_rtt_ms:.0f} ms.  "
                    "The DNS server is slow or far away, so every new site starts late.  "
                    "Compare your system resolver with the configured benchmarks."
                ),
            ))
        elif ratio > 3 and summary.avg_dns_ms >= _DNS_INFO_MS:
            findings.append(AnalysisFinding(
                severity="INFO", category="DNS",
                title=f"DNS latency slightly elevated ({summary.avg_dns_ms:.0f} ms)",
                detail=f"DNS is {ratio:.1f}× the ping RTT.  Not critical; consider a faster resolver.",
            ))

    if summary.avg_jitter_ms > 0:
        if summary.avg_jitter_ms >= 50:
            findings.append(AnalysisFinding(
                severity="HIGH", category="Jitter",
                title=f"Very high jitter — {summary.avg_jitter_ms:.0f} ms average",
                detail=(
                    "Jitter ≥ 50 ms severely degrades VoIP, video calls, and gaming.  "
                    "Check for Wi-Fi interference, bandwidth saturation, or a congested upstream link."
                ),
            ))
        elif summary.avg_jitter_ms >= 20:
            findings.append(AnalysisFinding(
                severity="WARN", category="Jitter",
                title=f"Elevated jitter — {summary.avg_jitter_ms:.0f} ms average",
                detail=(
                    "Jitter ≥ 20 ms can cause choppy VoIP and inconsistent gaming.  "
                    "Check for Wi-Fi interference or bandwidth contention."
                ),
            ))

    if summary.total_pings > 0:
        slow_pct = (summary.slow_pings / summary.total_pings) * 100
        if slow_pct >= 20:
            sev = "HIGH" if slow_pct >= 50 else "WARN"
            findings.append(AnalysisFinding(
                severity=sev, category="Latency",
                title=f"{slow_pct:.0f}% of pings exceeded the slow threshold",
                detail=(
                    f"{summary.slow_pings}/{summary.total_pings} pings were slow.  "
                    "Persistent high latency suggests chronic congestion, a poor WAN route, or ISP throttling."
                ),
            ))

    if summary.arp_events:
        n = len(summary.arp_events)
        findings.append(AnalysisFinding(
            severity="HIGH" if n >= 3 else "WARN", category="ARP",
            title=f"{n} ARP table change(s) detected",
            detail=(
                "ARP changes can mean a new device joined, a device was replaced, or active ARP spoofing.  "
                f"Events: {'; '.join(summary.arp_events[:5])}"
                + (" … (truncated)" if n > 5 else "")
            ),
        ))

    findings.extend(_tcp_findings(summary.entries))

    # Imported logs may come from another profile. Use the recorded hosts,
    # never the current configuration, and don't infer DNS failure from ICMP alone.
    from ipaddress import ip_address

    outcomes: dict[str, tuple[int, int]] = {}
    for entry in summary.entries:
        failed, total = outcomes.get(entry.host, (0, 0))
        outcomes[entry.host] = (failed + (entry.status == "FAIL"), total + 1)
    literal_ips, hostnames = [], []
    for host, (failed, total) in outcomes.items():
        try:
            ip_address(host)
            literal_ips.append((host, failed / total))
        except ValueError:
            hostnames.append((host, failed / total))
    if literal_ips and hostnames:
        ip, ip_rate = min(literal_ips, key=lambda pair: pair[1])
        name, name_rate = max(hostnames, key=lambda pair: pair[1])
        if name_rate >= 0.20 and ip_rate < 0.05:
            findings.append(AnalysisFinding(
                severity="WARN", category="DNS",
                title="Hostname and IP probes have different failure rates",
                detail=(f"{name} failed {name_rate:.0%} of the time; "
                        f"{ip} failed {ip_rate:.0%}. Compare DNS timings and test another "
                        "hostname; this alone does not prove DNS is failing."),
            ))

    if not findings:
        findings.append(AnalysisFinding(
            severity="INFO", category="Clean",
            title="No significant issues detected",
            detail=(
                f"Connection appears stable over this log period.  "
                f"Uptime: {format_uptime(summary.uptime_pct)},  avg RTT: {summary.avg_rtt_ms:.0f} ms,  "
                f"total pings: {summary.total_pings}."
            ),
        ))

    _order = {"HIGH": 0, "WARN": 1, "INFO": 2}
    findings.sort(key=lambda f: _order.get(f.severity, 3))
    return findings
