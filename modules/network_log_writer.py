"""
Network log dataclasses, file reader, summary computation, and analysis engine.

Extracted from modules/network_logger.py (S20-6 sprint split).
All public names remain importable from modules.network_logger for
backwards compatibility via re-exports in that module.
"""

import csv
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import List
import time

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


# ── Path helper ───────────────────────────────────────────────────────────────

def _default_log_dir() -> Path:
    """Return the directory where log files are stored (~/Documents/NetSentinel/logs)."""
    docs = Path.home() / "Documents" / "NetSentinel" / "logs"
    docs.mkdir(parents=True, exist_ok=True)
    return docs


def _log_path_for_session() -> Path:
    ts = time.strftime("%Y%m%d_%H%M%S")
    return _default_log_dir() / f"netlog_{ts}.csv"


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


# ── Summary computation ───────────────────────────────────────────────────────

def _compute_summary(entries: List[LogEntry], log_path: str) -> LogSummary:
    import datetime as _dt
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
        for is_fail, group in groupby(host_entries, key=lambda e: e.status == "FAIL"):
            if not is_fail:
                continue
            group_list = list(group)
            try:
                all_ts = []
                for e in host_entries:
                    try:
                        all_ts.append(_dt.datetime.fromisoformat(e.timestamp))
                    except Exception as exc:
                        _log.debug("bad timestamp %r: %s", e.timestamp, exc)
                if len(all_ts) > 1:
                    gaps = [(all_ts[i+1] - all_ts[i]).total_seconds()
                            for i in range(len(all_ts) - 1)]
                    interval = sum(gaps) / len(gaps)
                else:
                    interval = 60.0
                duration_s = len(group_list) * interval
                peak = max((e.rtt_ms for e in group_list if e.rtt_ms >= 0), default=0.0)
                summary.outages.append(OutageSummary(
                    host=host,
                    start=group_list[0].timestamp,
                    end=group_list[-1].timestamp,
                    duration_s=duration_s,
                    peak_latency_ms=peak,
                    consecutive_fails=len(group_list),
                ))
            except Exception as exc:
                _log.debug("outage group calculation failed: %s", exc)

    return summary


# ── Automatic log analysis ────────────────────────────────────────────────────

_TCP_CONNECTS_PER_CYCLE = 3
_TCP_LOST_WARN_PCT = 10.0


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
    import statistics as _stats
    import datetime as _dt

    findings: List[AnalysisFinding] = []
    n_out = len(summary.outages)

    if n_out > 0:
        total_s = sum(o.duration_s for o in summary.outages)
        longest_s = max(o.duration_s for o in summary.outages)
        sev = "HIGH" if n_out >= 5 or summary.uptime_pct < 95 else "WARN"
        findings.append(AnalysisFinding(
            severity=sev, category="Outages",
            title=f"{n_out} outage(s) — {summary.uptime_pct:.1f}% uptime",
            detail=(
                f"Total downtime: {total_s / 60:.1f} min.  "
                f"Longest single outage: {longest_s / 60:.1f} min."
            ),
        ))

    if n_out >= 2:
        try:
            hours = []
            for o in summary.outages:
                for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
                    try:
                        hours.append(_dt.datetime.strptime(o.start, fmt).hour)
                        break
                    except ValueError:
                        continue
            if hours:
                from collections import Counter as _Counter
                buckets = _Counter((h // 3) * 3 for h in hours)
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
        except Exception as exc:
            _log.debug("time-of-day analysis failed: %s", exc)

    if n_out >= 1:
        tracked_hosts = {e.host for e in summary.entries}
        outage_hosts  = {o.host for o in summary.outages}
        if len(tracked_hosts) > 1 and tracked_hosts == outage_hosts:
            findings.append(AnalysisFinding(
                severity="WARN", category="Outages",
                title="All monitored hosts affected simultaneously",
                detail=(
                    "Every tracked host had outages.  "
                    "Points to an upstream ISP issue or gateway restart rather than a per-host routing problem."
                ),
            ))

    if n_out >= 3:
        try:
            starts = []
            for o in summary.outages:
                for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
                    try:
                        starts.append(_dt.datetime.strptime(o.start, fmt))
                        break
                    except ValueError:
                        continue
            if len(starts) >= 3:
                starts.sort()
                gaps = [(starts[i + 1] - starts[i]).total_seconds() for i in range(len(starts) - 1)]
                mean_gap = _stats.mean(gaps)
                stdev_gap = _stats.stdev(gaps) if len(gaps) > 1 else 0.0
                if mean_gap > 60 and stdev_gap < mean_gap * 0.25:
                    findings.append(AnalysisFinding(
                        severity="WARN", category="Pattern",
                        title=f"Outages recurring every ~{mean_gap / 60:.0f} minutes",
                        detail=(
                            f"Gap between outages: {mean_gap / 60:.0f} min ± {stdev_gap / 60:.0f} min.  "
                            "Possible causes: STP reconvergence cycle, DHCP renewal loop, or a device rebooting on schedule."
                        ),
                    ))
        except Exception as exc:
            _log.debug("recurrence analysis failed: %s", exc)

    if summary.avg_dns_ms > 0 and summary.avg_rtt_ms > 0:
        ratio = summary.avg_dns_ms / summary.avg_rtt_ms
        if ratio > 5:
            findings.append(AnalysisFinding(
                severity="WARN", category="DNS",
                title=f"DNS latency is {ratio:.0f}× the ping RTT",
                detail=(
                    f"Avg DNS: {summary.avg_dns_ms:.0f} ms  vs  avg RTT: {summary.avg_rtt_ms:.0f} ms.  "
                    "Possible DNS hijacking, captive portal, or ISP DNS throttling.  "
                    "Compare your system resolver with the configured benchmarks."
                ),
            ))
        elif ratio > 3:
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
                f"Uptime: {summary.uptime_pct:.1f}%,  avg RTT: {summary.avg_rtt_ms:.0f} ms,  "
                f"total pings: {summary.total_pings}."
            ),
        ))

    _order = {"HIGH": 0, "WARN": 1, "INFO": 2}
    findings.sort(key=lambda f: _order.get(f.severity, 3))
    return findings
