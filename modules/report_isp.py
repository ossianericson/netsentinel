"""
ISP Accountability Report builder.

Extracted from modules/report_exporter.py (S20-5 sprint split).
All public names remain importable from modules.report_exporter for
backwards compatibility via re-exports in that module.
"""

import datetime
import html
import ipaddress
from dataclasses import dataclass, field
from pathlib import Path
from string import Template as _Template
from typing import List, Optional, Sequence

from modules.network_log_writer import Incident, format_uptime, merge_outages
from modules.traceroute_parse import HopLoss, lasting_loss_start
from modules.report_html import _CSS
from modules.colours import (
    EXPORT_TEXT, EXPORT_HEADING_FG, EXPORT_META,
    EXPORT_RED_FG, EXPORT_GREEN_FG, EXPORT_TEXT_DIM, EXPORT_NEUTRAL_GRAY,
    EXPORT_BORDER, EXPORT_ACCENT_FG,
    EXPORT_TH_BG, EXPORT_ISP_HEADER, EXPORT_NOTE_BG,
    GRADE_A_BG, GRADE_A_FG, GRADE_A_BORDER,
    GRADE_B_BG, GRADE_B_FG, GRADE_B_BORDER,
    GRADE_C_BG, GRADE_C_FG, GRADE_C_BORDER,
    GRADE_D_BG, GRADE_D_FG, GRADE_D_BORDER,
    GRADE_F_BG, GRADE_F_FG, GRADE_F_BORDER,
)


_ISP_CSS = _CSS + _Template("""
.isp-header { background: $EXPORT_ISP_HEADER; border-bottom: 3px solid $EXPORT_HEADING_FG; padding: 24px 32px 16px; }
.isp-header h1 { color: $EXPORT_TEXT; font-size: 1.6rem; }
.isp-header .sub { color: $EXPORT_META; font-size: 0.85rem; margin-top: 4px; }
.grade-box { display:inline-block; width:90px; height:90px; border-radius:50%;
  line-height:90px; text-align:center; font-size:3rem; font-weight:bold; margin-right:24px;
  vertical-align:middle; }
.grade-A { background:$GRADE_A_BG; color:$GRADE_A_FG; border:3px solid $GRADE_A_BORDER; }
.grade-B { background:$GRADE_B_BG; color:$GRADE_B_FG; border:3px solid $GRADE_B_BORDER; }
.grade-C { background:$GRADE_C_BG; color:$GRADE_C_FG; border:3px solid $GRADE_C_BORDER; }
.grade-D { background:$GRADE_D_BG; color:$GRADE_D_FG; border:3px solid $GRADE_D_BORDER; }
.grade-F { background:$GRADE_F_BG; color:$GRADE_F_FG; border:3px solid $GRADE_F_BORDER; }
.dim-row { display:flex; align-items:center; padding:10px 0; border-bottom:1px solid $EXPORT_TH_BG; }
.dim-name { flex:0 0 200px; color:$EXPORT_ACCENT_FG; font-size:0.9rem; }
.dim-bar-wrap { flex:1; background:$EXPORT_TH_BG; border-radius:6px; height:12px; margin:0 16px; }
.dim-bar { height:12px; border-radius:6px; }
.dim-grade { flex:0 0 30px; font-weight:bold; font-size:1.1rem; text-align:center; }
.dim-val { flex:0 0 100px; color:$EXPORT_META; font-size:0.8rem; text-align:right; }
.hop-table { font-size:0.82rem; }
.hop-table .loss-high { color:$EXPORT_RED_FG; font-weight:bold; }
.section-title { color:$EXPORT_HEADING_FG; font-size:1rem; font-weight:bold;
  margin:20px 0 8px; padding-bottom:4px; border-bottom:1px solid $EXPORT_BORDER; }
.evidence-note { background:$EXPORT_NOTE_BG; border-left:3px solid $EXPORT_HEADING_FG;
  padding:10px 14px; font-size:0.85rem; color:$EXPORT_META; margin:12px 0; border-radius:0 8px 8px 0; }
.watch-timeline { background:$EXPORT_NOTE_BG; color:$EXPORT_TEXT; padding:10px 14px;
  font-size:0.78rem; white-space:pre-wrap; border-radius:6px; }
""").substitute(
    EXPORT_ISP_HEADER=EXPORT_ISP_HEADER, EXPORT_HEADING_FG=EXPORT_HEADING_FG,
    EXPORT_TEXT=EXPORT_TEXT, EXPORT_META=EXPORT_META, EXPORT_TH_BG=EXPORT_TH_BG,
    EXPORT_ACCENT_FG=EXPORT_ACCENT_FG, EXPORT_BORDER=EXPORT_BORDER,
    EXPORT_NOTE_BG=EXPORT_NOTE_BG, EXPORT_RED_FG=EXPORT_RED_FG,
    GRADE_A_BG=GRADE_A_BG, GRADE_A_FG=GRADE_A_FG, GRADE_A_BORDER=GRADE_A_BORDER,
    GRADE_B_BG=GRADE_B_BG, GRADE_B_FG=GRADE_B_FG, GRADE_B_BORDER=GRADE_B_BORDER,
    GRADE_C_BG=GRADE_C_BG, GRADE_C_FG=GRADE_C_FG, GRADE_C_BORDER=GRADE_C_BORDER,
    GRADE_D_BG=GRADE_D_BG, GRADE_D_FG=GRADE_D_FG, GRADE_D_BORDER=GRADE_D_BORDER,
    GRADE_F_BG=GRADE_F_BG, GRADE_F_FG=GRADE_F_FG, GRADE_F_BORDER=GRADE_F_BORDER,
)


def _logger_uptime(log_summary, reachability_hint: bool):
    """(uptime_pct, outages) from the logger, a test address this network blocks left out
    when ``reachability_hint`` is on (modules/probe_reachability.py): a blocked host is
    not an ISP outage, and the complaint must not claim one."""
    if not log_summary:
        return None, []
    if reachability_hint:
        from modules.probe_reachability import uptime_excluding_blocked
        view = uptime_excluding_blocked(log_summary)
        return view.uptime_pct, view.outages
    return getattr(log_summary, "uptime_pct", 100.0), getattr(log_summary, "outages", [])


def _is_local(host: str) -> bool:
    """True for an address on the home network, so its outage is not the ISP's."""
    try:
        return ipaddress.ip_address(host).is_private
    except ValueError:
        return False


def _span(seconds: float) -> str:
    """'45 s', '12 min', '1 h 5 min'."""
    if seconds < 60:
        return f"{seconds:.0f} s"
    minutes = round(seconds / 60)
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h" + (f" {minutes % 60} min" if minutes % 60 else "")


@dataclass
class OutageEvidence:
    """The logger's outages, one entry per interruption, sorted by what they prove.

    ``connection``: every internet address stopped answering. ``partial``: only some did, so
    the line itself was up. ``local``: an address on the home network failed too, so the fault is there.
    """
    connection: List[Incident] = field(default_factory=list)
    partial: List[Incident] = field(default_factory=list)
    local: List[Incident] = field(default_factory=list)

    def sentence(self) -> str:
        parts = []
        if self.connection:
            total = _span(sum(i.duration_s for i in self.connection))
            parts.append(f"{len(self.connection)} recorded outage(s), {total} in total")
        else:
            parts.append("no outages recorded")
        if self.partial:
            parts.append(f"{len(self.partial)} time(s) only some test addresses stopped answering")
        return "; ".join(parts)


def outage_evidence(log_summary, reachability_hint: bool = True) -> Optional[OutageEvidence]:
    """None when nothing was monitored: that is "not measured", never "no outages"."""
    if not log_summary:
        return None
    _uptime, outages = _logger_uptime(log_summary, reachability_hint)
    entries = getattr(log_summary, "entries", None) or []
    blocked: set = set()
    if reachability_hint:
        from modules.probe_reachability import blocked_targets, moments_from_log
        blocked = {b.host for b in blocked_targets(moments_from_log(entries))}
    internet = {e.host for e in entries if not _is_local(e.host)} - blocked
    ev = OutageEvidence()
    for incident in merge_outages(outages):
        if any(_is_local(h) for h in incident.hosts):
            ev.local.append(incident)
        elif internet <= incident.hosts:
            ev.connection.append(incident)
        else:
            ev.partial.append(incident)
    return ev


def _monitored_period(log_summary) -> str:
    """'2026-12-20 08:00 to 2026-12-21 21:30', from the first and last check; '' if unknown."""
    entries = getattr(log_summary, "entries", None) or []
    if not entries:
        return ""
    first, last = (str(e.timestamp)[:16].replace("T", " ") for e in (entries[0], entries[-1]))
    return f"{first} to {last}"


def _outage_section(ev: Optional[OutageEvidence]) -> str:
    if ev is None:
        return ""
    rows = [(i, what) for group, what in (
                (ev.connection, "The whole connection: no internet address answered"),
                (ev.partial, "Only {hosts}; other addresses answered"),
                (ev.local, "The home network: {hosts} did not answer"))
            for i in group]
    rows.sort(key=lambda r: (r[0].start is not None, r[0].start or datetime.datetime.min))
    title = '<div class="section-title">Recorded Outages</div>'
    if not rows:
        return (title + f'<p style="color:{EXPORT_GREEN_FG}">'
                "No outages recorded during the monitoring period.</p>")
    body = "".join(
        f"<tr><td>{i.start.strftime('%Y-%m-%d %H:%M:%S') if i.start else '—'}</td>"
        f"<td>{_span(i.duration_s)}</td>"
        f"<td>{html.escape(what.format(hosts=', '.join(sorted(i.hosts))))}</td></tr>"
        for i, what in rows)
    return (title + "<table><thead><tr><th>Start</th><th>Duration</th>"
            f"<th>What stopped answering</th></tr></thead><tbody>{body}</tbody></table>"
            '<div class="evidence-note">Times are local. An outage takes at least two failed '
            "checks in a row.</div>")


def _path_note(mtr_result: Optional[Sequence[HopLoss]]) -> str:
    """What the hop table proves. Loss counts only where it lasts to the last hop (A4 rule)."""
    if not mtr_result:
        return ("One pass per hop: this shows the route, not packet loss. A hop shown with — did "
                "not answer, which many routers do; on its own that is not a fault. Run "
                "Hop-by-Hop Trace before exporting to include loss.")
    start = lasting_loss_start(mtr_result)
    if start is None:
        return ("No packet loss reaches the last hop. Loss shown on a hop before it means that "
                "router answers few probes itself, not that traffic is lost.")
    if all(r.loss_pct >= 100 for r in mtr_result if r.hop >= start.hop):
        return (f"Nothing from hop {start.hop} on answered. Some routers and sites never answer "
                "this test, so on its own this does not show where a fault is.")
    if start.hop <= 1:
        return ("Loss that lasts to the last hop starts at hop 1, the home router: check the "
                "Wi-Fi, the cable and the router first.")
    where = ("a second device on the home network or equipment at the ISP" if _is_local(start.ip)
             else "beyond the home router")
    return (f"Loss that lasts to the last hop starts at hop {start.hop}, {where}. "
            "The home router answers without this loss.")


def _graded(benchmark_result) -> bool:
    """False for the "N/A" result (too few checks), whose score of 0 is not a measurement."""
    return getattr(benchmark_result, "overall_grade", "") not in ("", "N/A")


def _download_source(ev) -> str:
    """'Speed Test, SUNET, Stockholm, 5 December 2026, 10:09' for a DownloadEvidence.

    Download speed is quoted only from a real Speed Test: the Health Check's 2 MB probe
    (diag_result.download_mbps) reads ~60 Mbps on a ~490 Mbps line, and this report is
    sent to the ISP (product-surface audit, step 3a)."""
    when = datetime.datetime.fromtimestamp(ev.ts).strftime("%d %B %Y, %H:%M").lstrip("0")
    return ", ".join(x for x in ("Speed Test", ev.server_name, ev.server_city, when) if x)


def _plan_share(ev, plan_mbps: float) -> str:
    """' — 43 % of the 500 Mbps plan' when a plan speed is set (step 3c), else ''."""
    if not ev or not plan_mbps or plan_mbps <= 0:
        return ""
    return f" — {ev.mbps * 100.0 / plan_mbps:.0f} % of the {plan_mbps:.0f} Mbps plan"


def _median_lines(speed_medians) -> List[str]:
    """'Telenor AB: 583 Mbps median of 16 tests' / 'SUNET: 215 Mbps (1 test)'."""
    out = []
    for m in speed_medians or []:
        if m.tests > 1:
            out.append(f"{m.server_name}: {m.median_mbps:.0f} Mbps median of {m.tests} tests")
        else:
            out.append(f"{m.server_name}: {m.median_mbps:.0f} Mbps (1 test)")
    return out


def _watch_evidence(connection_watch, watch_ts: Optional[float]):
    """(when, lost-SYN %, watch findings, timeline, modem lines) — None when no watch ran.

    ``connection_watch`` is a What's Wrong? CorrelationResult; ``watch_ts`` is
    when that run started.
    """
    timeline = (getattr(connection_watch, "watch_timeline", "") or "") if connection_watch else ""
    if not timeline:
        return None
    from modules.layer_watch import WATCH_CATEGORIES
    headlines = [f.headline for f in getattr(connection_watch, "findings", []) or []
                 if getattr(f, "category", "") in WATCH_CATEGORIES]
    lost = (getattr(connection_watch, "metrics", None) or {}).get("lost_syn_pct")
    when = (datetime.datetime.fromtimestamp(watch_ts).strftime("%d %B %Y, %H:%M").lstrip("0")
            if watch_ts else "")
    modem = list(getattr(connection_watch, "watch_modem", None) or [])
    return when, lost, headlines, timeline, modem


def _watch_section(connection_watch, watch_ts: Optional[float]) -> str:
    ev = _watch_evidence(connection_watch, watch_ts)
    if ev is None:
        return ""
    when, lost, headlines, timeline, modem = ev
    title = "Connection Watch — What's Wrong?" + (f" ({html.escape(when)})" if when else "")
    out = [f'<div class="section-title">{title}</div>']
    if lost is not None:
        out.append(f"<p><strong>{lost:.0f}%</strong> of new connections lost their first packet "
                   "(SYN) at least once during the watch.</p>")
    if headlines:
        out.append("<p>NetSentinel's diagnosis:</p><ul>"
                   + "".join(f"<li>{html.escape(h)}</li>" for h in headlines) + "</ul>")
    out.append(f'<pre class="watch-timeline">{html.escape(timeline)}</pre>')
    if modem:
        out.append('<div class="section-title">Modem Signal at Each Drop</div>')
        out.append("<ul>" + "".join(f"<li>{html.escape(m)}</li>" for m in modem) + "</ul>")
    out.append('<div class="evidence-note">Times are local. Every 2 seconds the watch tested each '
               "layer from this computer outward — local link, router, modem, internet ping, DNS, "
               "new TCP connections — so the first layer that fails shows where a drop happened."
               "</div>")
    return "\n".join(out)


def generate_isp_report(
    log_summary=None,
    diag_result=None,
    mtr_result=None,
    benchmark_result=None,
    m1_result=None,
    public_ip: str = "",
    isp_name: str = "",
    account_ref: str = "",
    connection_watch=None,
    watch_ts: Optional[float] = None,
    download_evidence=None,
    speed_medians=None,
    plan_mbps: float = 0.0,
    reachability_hint: bool = True,
) -> str:
    """
    Generate a self-contained HTML ISP Accountability Report.

    Download speed comes only from ``download_evidence`` (the newest Speed Test,
    speed_drop_detector.latest_download_evidence) and ``speed_medians``
    (speed_drop_detector.server_medians) — never from ``diag_result``. ``plan_mbps``
    (Settings → Internet plan) adds a "Plan speed" row and the share of it measured.

    Bundles: network grade, traceroute hop table with loss %, ping stats,
    DNS latency, outage log, and a plain-English summary paragraph — plus,
    when ``connection_watch`` (the last What's Wrong? CorrelationResult) ran
    a connection watch, its timeline, lost-SYN rate and modem readings.
    """
    ts  = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    now = datetime.datetime.now().strftime("%A %d %B %Y, %H:%M")

    if benchmark_result:
        grade_letter = benchmark_result.overall_grade
        grade_color  = benchmark_result.overall_color
        overall_txt  = html.escape(benchmark_result.overall_verdict)
        grade_css    = f"grade-{grade_letter}" if _graded(benchmark_result) else ""
        score        = (f"{benchmark_result.overall_score:.0f}/100"
                        if _graded(benchmark_result) else "not enough checks to grade")
    else:
        grade_letter = "N/A"
        grade_css    = ""
        grade_color  = EXPORT_NEUTRAL_GRAY
        overall_txt  = "No benchmark data available."
        score        = "—"

    dim_html = ""
    if benchmark_result and benchmark_result.dimensions:
        for d in benchmark_result.dimensions:
            bar_color = d.color
            dim_html += (
                f'<div class="dim-row">'
                f'<div class="dim-name">{html.escape(d.name)}</div>'
                f'<div class="dim-bar-wrap">'
                f'<div class="dim-bar" style="width:{d.score:.0f}%;background:{bar_color}"></div>'
                f'</div>'
                f'<div class="dim-grade" style="color:{bar_color}">{d.grade}</div>'
                f'<div class="dim-val">{html.escape(d.value_label)}</div>'
                f'</div>'
            )

    trace_hops = getattr(diag_result, "trace_hops", []) if diag_result else []
    mtr_rows_html = ""
    if mtr_result:
        for hop in mtr_result:
            cls = "loss-high" if hop.loss_pct > 10 and not hop.passes_through else ""
            avg, last = (f"{v:.1f} ms" if v >= 0 else "—" for v in (hop.avg_rtt, hop.last_rtt))
            mtr_rows_html += (
                f"<tr><td>{hop.hop}</td>"
                f"<td>{html.escape(hop.ip)}</td>"
                f"<td class='{cls}'>{hop.loss_pct:.1f}% of {hop.sent}</td>"
                f"<td>{avg}</td><td>{last}</td></tr>"
            )
    elif trace_hops:
        for h in trace_hops:
            rtt  = getattr(h, "rtt_ms", -1)
            mtr_rows_html += (
                f"<tr><td>{getattr(h,'hop','?')}</td>"
                f"<td>{html.escape(getattr(h,'ip','*'))}</td>"
                f"<td>—</td>"
                f"<td>{'—' if rtt < 0 else f'{rtt:.1f} ms'}</td>"
                f"<td>—</td></tr>"
            )
    hop_section = ""
    if mtr_rows_html:
        hop_section = f"""
<div class="section-title">Network Path (Traceroute / MTR)</div>
<table class="hop-table">
<thead><tr><th>Hop</th><th>IP Address</th><th>Packet Loss</th>
<th>Avg RTT</th><th>Last RTT</th></tr></thead>
<tbody>{mtr_rows_html}</tbody>
</table>
<div class="evidence-note">{html.escape(_path_note(mtr_result))}</div>"""

    uptime, _outages = _logger_uptime(log_summary, reachability_hint)
    outage_section = _outage_section(outage_evidence(log_summary, reachability_hint))

    watch_section = _watch_section(connection_watch, watch_ts)
    watch_howto = ("<li>The <strong>Connection Watch</strong> section is a timestamped, "
                   "layer-by-layer record of each drop, showing which layer failed first — the "
                   "home network, the modem, or the line beyond it.</li>") if watch_section else ""

    avg_rtt = getattr(log_summary, "avg_rtt_ms",   -1.0)  if log_summary else -1.0
    jitter  = getattr(log_summary, "avg_jitter_ms",-1.0)  if log_summary else -1.0
    if download_evidence:
        dl_cell = html.escape(f"{download_evidence.mbps:.1f} Mbps — "
                              f"{_download_source(download_evidence)}"
                              f"{_plan_share(download_evidence, plan_mbps)}")
    else:
        dl_cell = "Not measured (no Speed Test in the last 7 days)"
    plan_row = (f"<tr><td>Plan speed</td><td>{plan_mbps:.0f} Mbps</td></tr>"
                if plan_mbps and plan_mbps > 0 else "")
    medians = _median_lines(speed_medians)
    medians_row = (
        "<tr><td>Speed Test medians (30 days)</td><td>"
        + "<br>".join(html.escape(m) for m in medians) + "</td></tr>"
    ) if medians else ""

    def _fmt(val, suffix, default="Not measured"):
        return f"{val:.1f}{suffix}" if val and val > 0 else default

    metrics_rows = f"""
<tr><td>Uptime</td><td>{format_uptime(uptime) if uptime is not None else 'Not measured'}</td></tr>
<tr><td>Monitoring period</td><td>{html.escape(_monitored_period(log_summary) or 'Not monitored')}</td></tr>
<tr><td>Average Latency</td><td>{_fmt(avg_rtt,' ms')}</td></tr>
<tr><td>Average Jitter</td><td>{_fmt(jitter,' ms')}</td></tr>
{plan_row}
<tr><td>Download Speed</td><td>{dl_cell}</td></tr>
{medians_row}
<tr><td>Public IP</td><td>{html.escape(public_ip or 'Not detected')}</td></tr>
<tr><td>ISP</td><td>{html.escape(isp_name or 'Not specified')}</td></tr>
<tr><td>Account Reference</td><td>{html.escape(account_ref or '—')}</td></tr>
"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>NetSentinel — ISP Report {ts}</title>
<style>{_ISP_CSS}</style>
</head>
<body>
<div class="isp-header">
  <h1>NetSentinel — ISP Accountability Report</h1>
  <div class="sub">Generated: {now} &nbsp;|&nbsp; This report was built on this computer and has not been uploaded anywhere.</div>
</div>

<div class="module" style="margin-top:20px;display:flex;align-items:center">
  <div class="grade-box {grade_css}">{grade_letter}</div>
  <div>
    <div style="font-size:1.1rem;font-weight:bold;color:{grade_color}">
      Network Health Score: {score}
    </div>
    <div style="color:{EXPORT_TEXT_DIM};margin-top:6px;max-width:600px">{overall_txt}</div>
  </div>
</div>

<div class="module">
  <div class="section-title">Performance Breakdown</div>
  {dim_html or '<p>No benchmark data — run scans first.</p>'}
</div>

<div class="module">
  <div class="section-title">Key Metrics Summary</div>
  <table><tbody>{metrics_rows}</tbody></table>
</div>

{f'<div class="module">{hop_section}</div>' if hop_section else ''}
{f'<div class="module">{outage_section}</div>' if outage_section else ''}
{f'<div class="module">{watch_section}</div>' if watch_section else ''}

<div class="module">
  <div class="section-title">How to Use This Report</div>
  <ul style="padding-left:18px;line-height:1.9;color:{EXPORT_TEXT_DIM};font-size:0.9rem">
    <li>Share this HTML file or print it to PDF (Ctrl+P → Save as PDF) and attach to your ISP support ticket.</li>
    <li>Point the technician to the <strong>Network Path</strong> table and the note under it, which says where loss begins.</li>
    <li>The <strong>Recorded Outages</strong> section lists each interruption with its time, and says whether the whole connection was down.</li>
    {watch_howto}
    <li>The <strong>Network Health Score</strong> gives an at-a-glance summary of your connection quality.</li>
  </ul>
</div>

<p class="meta">
  NetSentinel &bull; Privacy-First Network Diagnostics &bull;
  All measurements taken locally &bull; {ts}
</p>
</body>
</html>"""


def generate_isp_complaint_text(
    log_summary=None,
    diag_result=None,
    benchmark_result=None,
    isp_name: str = "",
    account_ref: str = "",
    include_legal: bool = False,
    connection_watch=None,
    watch_ts: Optional[float] = None,
    download_evidence=None,
    speed_medians=None,
    plan_mbps: float = 0.0,
    reachability_hint: bool = True,
) -> str:
    """
    Return a plain-text ISP complaint script the user can paste into an email.

    Download speed comes only from ``download_evidence`` / ``speed_medians``, never
    from the Health Check's 2 MB probe in ``diag_result``. ``plan_mbps`` adds what the
    plan promises and the share of it measured.

    All measurements come from NetSentinel — no "run speedtest.net" (Principle 3).
    """
    import datetime as _dt
    now = _dt.datetime.now().strftime("%d %B %Y, %H:%M")

    avg_rtt = getattr(log_summary, "avg_rtt_ms",   -1.0) if log_summary else -1.0
    jitter  = getattr(log_summary, "avg_jitter_ms",-1.0) if log_summary else -1.0
    uptime, _outages = _logger_uptime(log_summary, reachability_hint)

    grade_note = ""
    if _graded(benchmark_result):
        grade_note = (
            f" (NetSentinel network health score: "
            f"{benchmark_result.overall_score:.0f}/100, grade {benchmark_result.overall_grade})"
        )

    isp_line  = f"To: {isp_name} Support" if isp_name else "To: [Your ISP] Support"
    ref_line  = f"Account / Ticket Ref: {account_ref}" if account_ref else ""

    def _fmt(val, suffix):
        return f"{val:.1f}{suffix}" if val and val > 0 else "not measured"

    uptime_line = f"{format_uptime(uptime)} uptime" if uptime is not None else "uptime not measured"
    period = _monitored_period(log_summary)
    if uptime is not None and period:
        uptime_line += f" (monitored {period})"
    rtt_line    = _fmt(avg_rtt, " ms average latency")
    jitter_line = _fmt(jitter, " ms average jitter")
    dl_line     = (
        f"{download_evidence.mbps:.1f} Mbps download speed ({_download_source(download_evidence)})"
        f"{_plan_share(download_evidence, plan_mbps)}"
        if download_evidence else "download speed not measured"
    )
    medians     = _median_lines(speed_medians)
    evidence    = outage_evidence(log_summary, reachability_hint)
    outage_line = evidence.sentence() if evidence else "outages not measured"

    legal_block = (
        "\n"
        "Under the Consumer Rights Act 2015 and Ofcom's General Conditions (UK),\n"
        "and / or the EU Electronic Communications Code, I am entitled to a service\n"
        "that meets the agreed performance characteristics. I formally request that\n"
        "you investigate and resolve the issues above within a reasonable timeframe\n"
        "and provide a written response with a reference number.\n"
    ) if include_legal else ""

    lines = [now, "", isp_line]
    if ref_line:
        lines.append(ref_line)
    lines += [
        "",
        f"Subject: Service Quality Issue — Measured Evidence{grade_note}",
        "",
        "Dear Support Team,",
        "",
        (
            "I am experiencing persistent performance issues with my broadband connection. "
            "I have monitored my connection using NetSentinel (a local network diagnostics tool) "
            "and recorded the following measurements:"
        ),
        "",
        *([f"  • My plan promises {plan_mbps:.0f} Mbps download."]
          if plan_mbps and plan_mbps > 0 else []),
        f"  • {uptime_line}",
        f"  • {rtt_line}",
        f"  • {jitter_line}",
        f"  • {dl_line}",
        *([f"  • Median download per Speed Test server, last 30 days: {'; '.join(medians)}"]
          if medians else []),
        f"  • {outage_line}",
        *_watch_complaint_lines(connection_watch, watch_ts),
        "",
        "Please investigate the cause of these issues and advise on the expected resolution timeline.",
        "After any changes on your side, I will re-run NetSentinel diagnostics to confirm improvement.",
    ]
    if legal_block:
        lines += ["", legal_block.rstrip()]
    lines += ["", "Yours faithfully,", "[Your name]", "[Your address / account number]"]

    return "\n".join(lines)


def _watch_complaint_lines(connection_watch, watch_ts: Optional[float]) -> List[str]:
    ev = _watch_evidence(connection_watch, watch_ts)
    if ev is None:
        return []
    when, lost, headlines, _timeline, modem = ev
    on = f" on {when}" if when else ""
    if lost is not None:
        lines = [f"  • During a connection watch{on}, {lost:.0f}% of new connections lost "
                 "their first packet (SYN)"]
    else:
        lines = [f"  • A connection watch{on} recorded the failures below"]
    lines += [f"  • NetSentinel's diagnosis: {h}" for h in headlines]
    if modem:
        lines.append("  • Modem signal at each drop:")
        lines += [f"      – {m}" for m in modem]
    lines.append("  (The full timestamped timeline is in the attached NetSentinel ISP report.)")
    return lines


def save_isp_report(
    output_path: Path,
    log_summary=None,
    diag_result=None,
    mtr_result=None,
    benchmark_result=None,
    m1_result=None,
    public_ip: str = "",
    isp_name: str = "",
    account_ref: str = "",
    connection_watch=None,
    watch_ts: Optional[float] = None,
    download_evidence=None,
    speed_medians=None,
    plan_mbps: float = 0.0,
    reachability_hint: bool = True,
) -> Path:
    """Save an ISP Accountability Report as HTML. Returns the output path."""
    content = generate_isp_report(
        log_summary=log_summary,
        diag_result=diag_result,
        mtr_result=mtr_result,
        benchmark_result=benchmark_result,
        m1_result=m1_result,
        public_ip=public_ip,
        isp_name=isp_name,
        account_ref=account_ref,
        connection_watch=connection_watch,
        watch_ts=watch_ts,
        download_evidence=download_evidence,
        speed_medians=speed_medians,
        plan_mbps=plan_mbps,
        reachability_hint=reachability_hint,
    )
    output_path.write_text(content, encoding="utf-8")
    return output_path
