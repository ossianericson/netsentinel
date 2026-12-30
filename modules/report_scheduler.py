"""
ReportScheduler — generates periodic status reports from MetricStore data (T2#9).

Builds a self-contained HTML summary covering:
  • Fleet availability (uptime % per device for 24h / 7d / 30d)
  • TLS certificate status
  • Service heartbeat status
  • Recent device events (last 24h)

Can generate on demand (generate_now) or be driven by a QTimer/worker.

Architecture rules observed:
  • Pure Python — no PyQt6, no ui/ imports (ARCH RULE 3).
  • MetricStore injected as constructor parameter.
  • Output is a Path; callers decide where to put it.
"""

from __future__ import annotations

import datetime
import html
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from modules.app_paths import user_home
from modules.metric_store import MetricStore
from modules.network_log_writer import format_uptime
from modules.uptime_summary import DAY, MONTH, WEEK, average_uptime, devices_checked, row_name, sleeps, uptime_over
from modules.version import APP_VERSION

_log = logging.getLogger(__name__)


# ── Minimal CSS shared with this module (light-mode, print-friendly) ─────────

_CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
body { font-family: 'Segoe UI', Arial, sans-serif; background: #F4F4F4;
       color: #1A1A2E; padding: 24px; max-width: 1200px; margin: 0 auto; }
h1  { color: #1A3A5C; font-size: 18px; margin-bottom: 4px; }
h2  { color: #1A3A5C; font-size: 14px; margin: 18px 0 8px; }
.subtitle { color: #5A6A7A; font-size: 11px; margin-bottom: 20px; }
.kpi-row { display: flex; gap: 12px; margin-bottom: 20px; flex-wrap: wrap; }
.kpi { background: #fff; border: 1px solid #D4D4D4; border-left: 3px solid #0078D4;
       padding: 8px 14px; min-width: 120px; }
.kpi .label { font-size: 9px; font-weight: bold; color: #5A6A7A; text-transform: uppercase; }
.kpi .value { font-size: 22px; font-weight: bold; color: #1A1A2E; }
.section { background: #fff; border: 1px solid #D4D4D4; margin-bottom: 14px; }
.section-title { background: #fff; border-bottom: 1px solid #ECECEC;
                 padding: 6px 12px; font-size: 13px; font-weight: bold; color: #1A1A2E; }
table { width: 100%; border-collapse: collapse; font-size: 11px; }
th { background: #1A3A5C; color: #fff; text-align: left;
     padding: 4px 8px; font-size: 11px; font-weight: bold; }
td { padding: 4px 8px; border-bottom: 1px solid #EAEAEA; vertical-align: middle; }
tr:nth-child(even) td { background: #F7F9FC; }
tr:hover td { background: #EEF4FF; }
.up     { color: #2E7D32; font-weight: bold; }
.down   { color: #D93025; font-weight: bold; }
.warn   { color: #F59E0B; font-weight: bold; }
.meta   { color: #9BA8B4; font-size: 10px; margin-top: 24px;
          border-top: 1px solid #D4D4D4; padding-top: 10px; }
@media print {
  body { background: #fff !important; padding: 12px; }
}
"""


# ── Report config ─────────────────────────────────────────────────────────────

@dataclass
class ReportConfig:
    """Configuration for a scheduled report."""
    output_dir:     Path         = field(default_factory=lambda: user_home() / "NetSentinel-Reports")
    interval_hours: float        = 24.0     # 24 = daily, 168 = weekly
    formats:        List[str]    = field(default_factory=lambda: ["html"])
    enabled:        bool         = True
    max_reports:    int          = 30       # keep last N reports per format


# ── HTML generation ───────────────────────────────────────────────────────────

def generate_status_report(store: MetricStore) -> str:
    """
    Build a self-contained HTML status report from MetricStore data.
    Returns the HTML string.
    """
    ts_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # ── Uptime table ──────────────────────────────────────────────────────────
    uptime_rows = store.query_uptime_table()

    # The tiles are about the devices in the home that are watched now, as in the app.
    watched = devices_checked(uptime_rows)
    watched_ips = {r["ip"] for r in watched}
    healthy = degraded = critical = 0
    asleep = False
    uptime_html_rows = ""
    for r in uptime_rows:
        # None: no samples, or a history that is shorter than the column. That is "no data", never 100 %.
        windows = [uptime_over(r, hours) for hours in (DAY, WEEK, MONTH)]
        known   = [p for p in windows if p is not None]
        worst   = min(known) if known else None
        cls     = "" if worst is None else ("up" if worst >= 99.0 else ("warn" if worst >= 95.0 else "down"))
        if cls in ("warn", "down") and sleeps(store, r["ip"]):
            cls, asleep = "", True      # a phone that sleeps is no fault: the figure, no verdict
        if r["ip"] not in watched_ips or worst is None or not cls:
            pass  # no verdict: an internet address, gone, asleep, or never checked
        elif worst >= 99.0:
            healthy += 1
        elif worst >= 95.0:
            degraded += 1
        else:
            critical += 1
        hostname = html.escape(row_name(r))
        ip       = html.escape(r["ip"])
        cells    = "".join(
            f'<td class="{cls}">{format_uptime(p)}</td>' if p is not None else "<td>—</td>" for p in windows
        )
        uptime_html_rows += f"<tr><td>{ip}</td><td>{hostname}</td>{cells}</tr>"
    uptime_section = (
        "<table><thead><tr>"
        "<th>IP</th><th>Hostname</th><th>24H</th><th>7D</th><th>30D</th>"
        f"</tr></thead><tbody>{uptime_html_rows}</tbody></table>"
        if uptime_html_rows else "<p style='padding:8px;color:#9BA8B4'>No availability data recorded yet.</p>"
    ) + ("<p style='padding:8px'>Phones, tablets and watches do not answer while they "
         "sleep, so their figures are not rated.</p>" if asleep else "")

    # ── TLS cert status ───────────────────────────────────────────────────────
    cert_rows = store.query_cert_status(hours=168.0)
    cert_ok = cert_expiring = cert_expired = cert_error = 0
    cert_html_rows = ""
    for r in cert_rows:
        if r.error:
            cls = "warn"; status = "UNREACHABLE"; cert_error += 1
        elif r.is_expired:
            cls = "down"; status = "EXPIRED"; cert_expired += 1
        elif r.days_remaining is not None and r.days_remaining < 30:
            cls = "warn"; status = f"EXPIRING ({r.days_remaining}d)"; cert_expiring += 1
        else:
            cls = "up"; status = "OK"; cert_ok += 1
        cert_html_rows += (
            f'<tr><td>{html.escape(r.host)}</td><td>{r.port}</td>'
            f'<td class="{cls}">{status}</td>'
            f'<td>{html.escape(r.not_after or "—")}</td>'
            f'<td>{html.escape(r.issuer or "—")}</td></tr>'
        )
    cert_section = (
        "<table><thead><tr>"
        "<th>Host</th><th>Port</th><th>Status</th><th>Expires</th><th>Issuer</th>"
        f"</tr></thead><tbody>{cert_html_rows}</tbody></table>"
        if cert_html_rows else "<p style='padding:8px;color:#9BA8B4'>No certificate checks recorded yet.</p>"
    )

    # ── Service heartbeat ─────────────────────────────────────────────────────
    svc_rows = store.query_service_status(hours=24.0)
    svc_up = svc_down = 0
    svc_html_rows = ""
    for r in svc_rows:
        if r.up:
            cls = "up"; status = "UP"; svc_up += 1
        else:
            cls = "down"; status = "DOWN"; svc_down += 1
        rtt = f"{r.rtt_ms:.1f} ms" if r.rtt_ms is not None else "—"
        svc_html_rows += (
            f'<tr><td>{html.escape(r.label or f"{r.host}:{r.port}")}</td>'
            f'<td>{html.escape(r.host)}</td><td>{r.port}</td>'
            f'<td class="{cls}">{status}</td><td>{rtt}</td></tr>'
        )
    svc_section = (
        "<table><thead><tr>"
        "<th>Service</th><th>Host</th><th>Port</th><th>Status</th><th>RTT</th>"
        f"</tr></thead><tbody>{svc_html_rows}</tbody></table>"
        if svc_html_rows else "<p style='padding:8px;color:#9BA8B4'>No service checks recorded yet.</p>"
    )

    # ── Recent device events (last 24h) ───────────────────────────────────────
    events = store.query_device_events(hours=24.0)[:50]   # cap at 50
    event_html_rows = ""
    for e in events:
        when = datetime.datetime.fromtimestamp(e.ts).strftime("%Y-%m-%d %H:%M:%S")
        cls  = {"JOINED": "up", "LEFT": "warn", "DOWN": "down",
                "DEGRADED": "warn", "RECOVERED": "up"}.get(e.event_type, "")
        event_html_rows += (
            f'<tr><td>{when}</td>'
            f'<td class="{cls}">{html.escape(e.event_type)}</td>'
            f'<td>{html.escape(e.ip)}</td>'
            f'<td>{html.escape(e.mac or "—")}</td>'
            f'<td>{html.escape(e.detail or "—")}</td></tr>'
        )
    event_section = (
        "<table><thead><tr>"
        "<th>Time</th><th>Event</th><th>IP</th><th>MAC</th><th>Detail</th>"
        f"</tr></thead><tbody>{event_html_rows}</tbody></table>"
        if event_html_rows else "<p style='padding:8px;color:#9BA8B4'>No device events in the last 24 hours.</p>"
    )

    fleet_str = format_uptime(average_uptime(uptime_rows))

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>NetSentinel — Status Report {ts_str}</title>
<style>{_CSS}</style>
</head>
<body>
<h1>NetSentinel — Status Report</h1>
<p class="subtitle">Generated {ts_str}</p>

<div class="kpi-row">
  <div class="kpi"><div class="label">Devices Monitored</div><div class="value">{len(watched)}</div></div>
  <div class="kpi"><div class="label">Healthy (≥99%)</div><div class="value">{healthy}</div></div>
  <div class="kpi"><div class="label">Degraded</div><div class="value">{degraded}</div></div>
  <div class="kpi"><div class="label">Critical (&lt;95%)</div><div class="value">{critical}</div></div>
  <div class="kpi"><div class="label">Average Uptime (24h)</div><div class="value">{fleet_str}</div></div>
  <div class="kpi"><div class="label">Certs OK</div><div class="value">{cert_ok}</div></div>
  <div class="kpi"><div class="label">Services Up</div><div class="value">{svc_up}</div></div>
  <div class="kpi"><div class="label">Services Down</div><div class="value">{svc_down}</div></div>
</div>

<div class="section">
  <div class="section-title">Device Uptime</div>
  {uptime_section}
</div>

<div class="section">
  <div class="section-title">TLS Certificate Status</div>
  {cert_section}
</div>

<div class="section">
  <div class="section-title">Service Heartbeat Status</div>
  {svc_section}
</div>

<div class="section">
  <div class="section-title">Recent Device Events (last 24h)</div>
  {event_section}
</div>

<p class="meta">NetSentinel v{APP_VERSION} &mdash; report generated {ts_str}</p>
</body>
</html>"""


def generate_status_summary(store: MetricStore) -> str:
    """The status report in a few plain-text lines, for pasting into a message."""
    lines = [f"NetSentinel network summary, {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}"]
    grade = store.query_last_grade()
    if grade and grade["grade"] != "N/A":
        when = datetime.datetime.fromtimestamp(grade["ts"]).strftime("%Y-%m-%d %H:%M")
        lines.append(f"Network grade: {grade['grade']} ({grade['score']:.0f}/100), graded {when}")
    else:
        lines.append("Network grade: not graded yet")

    rows = store.query_uptime_table()
    n = len(devices_checked(rows))
    lines.append(f"Uptime, last 24 hours: {format_uptime(average_uptime(rows))} on average over "
                 f"{n} device{'s' if n != 1 else ''}" if n else "Uptime, last 24 hours: not monitored")

    services = store.query_service_status(hours=24.0)
    down = [r.label or f"{r.host}:{r.port}" for r in services if not r.up]
    if services:
        lines.append(f"Services: {len(services) - len(down)} of {len(services)} up"
                     + (f"; down: {', '.join(down)}" if down else ""))

    certs = store.query_cert_status(hours=168.0)
    bad = [r.host for r in certs if not r.error and (
        r.is_expired or (r.days_remaining is not None and r.days_remaining < 30))]
    if certs:
        lines.append(f"Certificates: {len(certs)} checked"
                     + (f"; expired or expiring within 30 days: {', '.join(bad)}" if bad else ""))

    kinds = [e.event_type for e in store.query_device_events(hours=24.0)]
    lines.append(f"Last 24 hours: {kinds.count('JOINED')} device(s) joined, "
                 f"{kinds.count('DOWN')} device-down event(s)")
    return "\n".join(lines)


# ── Scheduler ─────────────────────────────────────────────────────────────────

class ReportScheduler:
    """
    Generates periodic HTML status reports from MetricStore data.

    Parameters
    ----------
    store : MetricStore
        Injected MetricStore singleton.
    config : ReportConfig
        Schedule and output settings. Can be replaced via set_config().
    on_saved : callable | None
        Called with the Path of the saved report after each successful generation.
    """

    def __init__(
        self,
        store: MetricStore,
        config: Optional[ReportConfig] = None,
        on_saved=None,
    ):
        self._store    = store
        self._config   = config or ReportConfig()
        self._on_saved = on_saved
        self._last_run: float = 0.0

    def set_config(self, config: ReportConfig) -> None:
        self._config = config

    def get_config(self) -> ReportConfig:
        return self._config

    def is_due(self) -> bool:
        """Return True if the interval has elapsed since the last run."""
        if not self._config.enabled:
            return False
        elapsed = time.time() - max(self._last_run, self._newest_report_ts())
        return elapsed >= self._config.interval_hours * 3600

    def _newest_report_ts(self) -> float:
        """When the newest report in the folder was written. ``_last_run`` alone forgets the
        schedule at every start of the app, so a daily report was written at each start."""
        try:
            return max((p.stat().st_mtime
                        for p in Path(self._config.output_dir).glob("netsentinel-report-*.html")),
                       default=0.0)
        except OSError:
            _log.debug("could not read the report folder", exc_info=True)
            return 0.0

    def generate_now(self, force: bool = False) -> List[Path]:
        """
        Generate reports in all configured formats immediately. ``force`` is the user's own
        Generate Now, which works with the schedule switched off too.
        Returns a list of saved file paths.
        Creates the output directory if it does not exist.
        Raises ValueError for a relative output directory (ARCH RULE 23): it would resolve
        against the process CWD, which for a source launch is the repo and for an installed
        build is wherever the shortcut started it.
        """
        if not self._config.enabled and not force:
            return []

        out_dir = Path(self._config.output_dir)
        if not out_dir.is_absolute():
            raise ValueError(f"report output folder is not an absolute path: {str(out_dir)!r}")
        out_dir.mkdir(parents=True, exist_ok=True)

        ts_tag   = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        saved: List[Path] = []

        for fmt in self._config.formats:
            fmt = fmt.lower()
            if fmt == "html":
                content = generate_status_report(self._store)
                path    = out_dir / f"netsentinel-report-{ts_tag}.html"
                path.write_text(content, encoding="utf-8")
                saved.append(path)
            # (csv / json formats can be added here in future)

        self._last_run = time.time()
        self._prune_old(out_dir)

        for path in saved:
            if self._on_saved:
                self._on_saved(path)

        return saved

    def run_if_due(self) -> List[Path]:
        """Generate reports only if the schedule interval has elapsed."""
        if self.is_due():
            return self.generate_now()
        return []

    # ── Housekeeping ──────────────────────────────────────────────────────────

    def _prune_old(self, out_dir: Path) -> None:
        """Delete oldest HTML reports beyond max_reports."""
        reports = sorted(out_dir.glob("netsentinel-report-*.html"))
        excess = len(reports) - self._config.max_reports
        for path in reports[:excess]:
            try:
                path.unlink()
            except OSError:
                pass  # non-fatal
