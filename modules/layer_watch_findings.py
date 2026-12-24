"""Connection watch — plain-English findings and the technical timeline.

Split out of modules/layer_watch.py (size limit, RULE-AH1). ``watch_findings``
turns a ``WatchResult`` into one ``CorrelatedFinding`` per failing layer;
``format_timeline`` renders the layer-by-layer log used by exports. Import
them from here: layer_watch does not re-export them, as that made a
py/cyclic-import (RULE-LINT5).

Pure Python — no PyQt imports.
"""
from __future__ import annotations

import statistics
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from modules import connection_timing as ct
from modules import modem_context as mc
from modules.connection_timing import SetupTiming
from modules.layer_watch import (
    _connect_stats, _LAYER_CATEGORY, CAT_LOAD, LAYER_HEALTHY, NCSI_URL, classify_round, LAYER_DNS, LAYER_LOCAL_LINK, LAYER_OS_CHECK, LAYER_ROUTER,
    LAYER_TCP, LAYER_UPSTREAM, CAT_SETUP_DNS, CAT_SETUP_SERVER, CAT_SETUP_SYN,
    CAT_SETUP_REFUSED, CAT_SETUP_TLS, CAT_TCP, CAT_TCP_SLOW, SYN_RETRY_MS, TCP_TIMEOUT_S,
    Episode, WatchResult,
)
from modules.root_cause_types import HIGH, INFO, LOW, MEDIUM, CorrelatedFinding

__all__ = ["watch_findings", "format_timeline", "CAT_LOAD_LIMITED"]

# The load test's server is throttled on this network (load_burst.THROTTLE_REASON):
# an Info note in place of the under-load comparison, which would compare idle with idle.
CAT_LOAD_LIMITED = "Load Test Server Limited"

# "Connections slow to start": at least this many timed connects, and at least
# this share of them lost a SYN, with no outright drop episodes.
SLOW_START_MIN_ATTEMPTS = 10
SLOW_START_RATE         = 0.10

# A connection-setup layer is reported when at least this many timed
# connections were slow there — one outlier in a 2-minute watch is noise.
SETUP_MIN_HITS = 2

_LAYER_SHORT = {
    LAYER_LOCAL_LINK: "device → router failed",
    LAYER_ROUTER:     "router → modem failed",
    LAYER_UPSTREAM:   "configured internet probe did not respond",
    LAYER_DNS:        "DNS lookup failed",
    LAYER_TCP:        "TCP connect to internet failed (ping OK)",
    LAYER_OS_CHECK:   "OS connectivity check failed",
}


# ── Plain-English findings ───────────────────────────────────────────────────

def _hms(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%H:%M:%S")


def _episode_line(e: Episode) -> str:
    when = _hms(e.start_ts) if e.rounds == 1 else f"{_hms(e.start_ts)}–{_hms(e.end_ts)}"
    return f"{when} ({e.rounds} check{'s' if e.rounds != 1 else ''})"


def _when_list(episodes: List[Episode], limit: int = 10) -> str:
    lines = [_episode_line(e) for e in episodes[:limit]]
    if len(episodes) > limit:
        lines.append(f"…and {len(episodes) - limit} more")
    return "When: " + ", ".join(lines) + "."


def _duration_text(seconds: float) -> str:
    s = int(round(seconds))
    return f"{s // 60} min {s % 60} s" if s >= 60 and s % 60 else (f"{s // 60} min" if s >= 60 else f"{s} s")


_SEVERITY = {
    LAYER_LOCAL_LINK: HIGH, LAYER_ROUTER: HIGH, LAYER_UPSTREAM: HIGH,
    LAYER_DNS: MEDIUM, LAYER_TCP: HIGH, LAYER_OS_CHECK: LOW,
}

_BEYOND_ROUTER_FIX = (
    "If you use a 4G/5G modem, check its signal on its card under Hardware — a weak main carrier "
    "(low SINR) commonly causes this, and locking to a stronger band often helps. If the "
    "signal looks fine, send this report to your ISP (Copy as Markdown or Export…): it "
    "shows the exact times connections failed while your own network was healthy.")

_VERIFY = ("Run this check again — it is fixed when the watch sees no drops. "
           "Allow 10–15 minutes after changing a setting before re-checking.")


def _texts(layer: str, res: WatchResult, eps: List[Episode]) -> Tuple[str, str, str]:
    modem = f"{res.modem_host}" if res.modem_host else None
    gw = res.gateway_ip or "your router"
    once = len(eps) == 1        # one drop in the whole watch is not "keeps dropping"
    if layer == LAYER_TCP:
        reached = "Your router and modem answered" if modem else "Your router answered"
        dns_too = any(s.dns_system is False or s.dns_direct is False
                      for e in eps for s in e.samples)
        kept = ("ping kept working — but new connections to websites failed, and name "
                "lookups failed at the same moments" if dns_too else
                "ping and name lookups kept working — but new connections to websites failed")
        detail = (f"{reached} every time, and {kept}. A ping-only check would call this line "
                  "healthy. This pattern usually means the mobile radio link or the ISP is "
                  "dropping connections, often under load.")
        if not modem:
            detail += (" NetSentinel could not find your modem's management page, so the "
                       "router itself cannot be ruled out.")
        return (f"Connections {'were' if once else 'are being'} cut beyond your router", detail,
                _BEYOND_ROUTER_FIX)
    if layer == LAYER_ROUTER:
        return (f"Your router {'lost' if once else 'is losing'} its connection to the modem",
                f"Your device could still reach the router, but the router could not reach the "
                f"modem at {modem}. Everything beyond the modem was cut off at the same moments.",
                "Reseat or replace the cable between router and modem, restart the router, and "
                "check the WAN/Internet status page in the router's app.")
    if layer == LAYER_UPSTREAM:
        if modem:
            detail = (f"Your router and the modem at {modem} answered, but nothing on the "
                      f"internet did (including {res.public_ping_target}). The modem lost its mobile/ISP connection, "
                      "or the ISP had a short outage.")
        else:
            detail = (f"Your router answered, but the probe at {res.public_ping_target} did not. "
                      "The modem or ISP connection dropped — or the router or the cable to the "
                      "modem, since NetSentinel could not find the modem's management page to "
                      "tell them apart.")
        return (f"The internet link {'dropped once' if once else 'keeps dropping'} (modem or ISP)", detail,
                "Check the modem's status page and lights for a lost connection or weak signal. "
                "If it keeps happening, contact your ISP with the times below.")
    if layer == LAYER_LOCAL_LINK:
        return (f"Your device {'lost' if once else 'keeps losing'} its connection to the router",
                f"At these moments this device could not reach the router at {gw}, so nothing "
                "beyond it could work either.",
                "This is usually Wi-Fi: weak signal, roaming between mesh nodes, or band "
                "steering. Move closer to a router or mesh node, try turning off Fast Roaming / "
                "band steering in the router settings, or test with a network cable.")
    if layer == LAYER_DNS:
        direct_ok = any(s.dns_direct for e in eps for s in e.samples)
        server = res.dns_server or "your DNS server"
        direct = res.direct_dns_server or "a public DNS server"
        if direct_ok:
            detail = (f"Your DNS server ({server}) stopped answering while {direct} still "
                      "answered — the problem is that DNS server, not your connection.")
            fix = (f"Switch your router's (or this device's) DNS to {direct}, which kept "
                   "answering, then run this check again.")
        else:
            detail = (f"Both your DNS server ({server}) and {direct} failed to answer while "
                      "connections to websites still worked.")
            fix = ("Something between this device and the internet is blocking DNS. Check for "
                   "a firewall, VPN or router security feature that filters DNS, then run this "
                   "check again.")
        return ("Name lookups failed for a moment" if once and eps[0].rounds < 5 else
                "Name lookups keep failing"), detail, fix
    if res.web_url != NCSI_URL:
        return ("Configured HTTP check failed",
                f"TCP checks worked, but the configured endpoint ({res.web_url}) did not respond as expected.",
                "Check the test URL or select another reachable HTTP endpoint in Settings.")
    return ("Windows' internet check fails even though the internet works",
            "Websites were reachable, but the test Windows uses to decide whether to show "
            "'No internet' failed. Apps that trust that indicator — some speed-test and smart-"
            "home apps — may report no connection.",
            "This is often half-working IPv6 or a firewall/proxy blocking msftconnecttest.com. "
            "If your ISP does not fully support IPv6, try turning IPv6 off in the router.")


def watch_findings(res: WatchResult) -> List[CorrelatedFinding]:
    """One finding per failing layer, ladder order (closest to the device first)."""
    total = len(res.rounds)
    attempts, retried, conn_failed = res.connect_stats()
    lost = retried + conn_failed
    drop_readings = mc.drop_readings(res)
    findings: List[CorrelatedFinding] = []
    for layer in (LAYER_LOCAL_LINK, LAYER_ROUTER, LAYER_UPSTREAM, LAYER_DNS, LAYER_TCP, LAYER_OS_CHECK):
        eps = [e for e in res.episodes if e.layer == layer]
        if not eps:
            continue
        failed = sum(e.rounds for e in eps)
        headline, detail, fix = _texts(layer, res, eps)
        detail = (f"{detail}\n\n{len(eps)} drop{'s' if len(eps) != 1 else ''} in a "
                  f"{_duration_text(res.duration_s)} watch ({failed} of {total} checks failed). "
                  f"{_when_list(eps)}")
        if layer == LAYER_TCP and lost:
            detail += " " + _lost_syn_sentence(attempts, retried, conn_failed)
        if layer in (LAYER_UPSTREAM, LAYER_TCP):
            readings = [r for r in drop_readings if r.layer == layer]
            if readings:
                detail += "\n\nModem at the drops: " + "; ".join(
                    f"{_hms(r.episode_ts)} {mc.format_drop_reading(r)}" for r in readings[:5])
        findings.append(CorrelatedFinding(
            source="Connection Watch",
            category=_LAYER_CATEGORY[layer],
            severity=_SEVERITY[layer],
            headline=headline,
            detail=detail,
            remediation=fix,
            verify_step=_VERIFY,
        ))

    has_drops = any(e.layer == LAYER_TCP for e in res.episodes)
    if (not has_drops and attempts >= SLOW_START_MIN_ATTEMPTS
            and lost / attempts >= SLOW_START_RATE):
        findings.append(CorrelatedFinding(
            source="Connection Watch",
            category=CAT_TCP_SLOW,
            severity=MEDIUM,
            headline="New connections often need a second try to get through",
            detail=("Ping kept working, but new connections to websites regularly lost their "
                    "first packet and only connected on a retry, about 1 second late. Pages "
                    "feel sluggish and some apps give up. This is often the early stage of "
                    "connections being cut beyond your router (mobile radio link or ISP). "
                    + _lost_syn_sentence(attempts, retried, conn_failed)),
            remediation=_BEYOND_ROUTER_FIX,
            verify_step=_VERIFY,
        ))
    _setup_findings(res, findings)
    _load_finding(res, findings)
    return findings


# ── Optional load test ───────────────────────────────────────────────────────

# Report "fails under load" when connections under load lost their first packet
# at least this many points more often than idle ones — and at least twice as often.
LOAD_MIN_ATTEMPTS = 6
LOAD_MIN_DIFF_PTS = 15.0


def _load_stats(res: WatchResult):
    def _pct(rounds):
        attempts, retried, failed = _connect_stats(rounds)
        return (100.0 * (retried + failed) / attempts if attempts else None), attempts

    def _failed(rounds):
        return sum(1 for r in rounds if classify_round(r, res.untestable) != LAYER_HEALTHY)
    under = [r for r in res.rounds if r.under_load]
    idle = [r for r in res.rounds if not r.under_load]
    u_pct, u_n = _pct(under)
    i_pct = _pct(idle)[0]
    return under, idle, u_pct, u_n, i_pct, _failed(under), _failed(idle)


def _load_line(res: WatchResult) -> Optional[str]:
    ld = res.load
    if ld is None:
        return None
    if ld.not_testable:
        return (f"Load test {_hms(ld.start_ts)} for {ld.seconds:.0f} s: not measured — "
                f"{ld.not_testable_reason}")
    under, idle, u_pct, _u_n, i_pct, f_u, f_i = _load_stats(res)
    head = (f"Load test {_hms(ld.start_ts)} for {ld.seconds:.0f} s: {ld.mbps:.1f} Mbit/s, "
            f"{ld.bytes / 1e6:.1f} MB" + (" (data cap reached)" if ld.capped else "")
            + (f" — download failed ({ld.error})" if ld.error else ""))
    if u_pct is None or i_pct is None:
        return head
    return (f"{head} · lost-SYN {u_pct:.0f}% under load vs {i_pct:.0f}% idle · "
            f"failed checks {f_u}/{len(under)} vs {f_i}/{len(idle)}")


def _load_finding(res: WatchResult, findings: List[CorrelatedFinding]) -> None:
    ld = res.load
    if ld is None:
        return
    if ld.not_testable:
        findings.append(CorrelatedFinding(
            source="Connection Watch", category=CAT_LOAD_LIMITED, severity=INFO,
            headline="The load test could not measure your line",
            detail=(f"{ld.not_testable_reason} Every download connection received a few KB "
                    "and then stopped, so the line was never busy and the comparison with "
                    "the idle line was skipped."),
            remediation=("Open Settings → Monitoring → Probe Targets and choose another "
                         "download address for the load test, then run this check again."),
            verify_step=_VERIFY,
        ))
        return
    under, idle, u_pct, u_n, i_pct, f_u, f_i = _load_stats(res)
    if u_pct is None or i_pct is None or u_n < LOAD_MIN_ATTEMPTS:
        return
    if u_pct < i_pct + LOAD_MIN_DIFF_PTS or u_pct < 2 * i_pct:
        return
    findings.append(CorrelatedFinding(
        source="Connection Watch", category=CAT_LOAD, severity=HIGH,
        headline="Connections fail much more often when the line is busy",
        detail=(f"During a {ld.seconds:.0f}-second download test ({ld.mbps:.1f} Mbit/s, "
                f"{ld.bytes / 1e6:.1f} MB) {u_pct:.0f}% of new connections lost their first "
                f"packet, against {i_pct:.0f}% while the line was idle; {f_u} of {len(under)} "
                f"checks failed during the test, {f_i} of {len(idle)} otherwise. A link that "
                "breaks down under load is why streaming, video calls and speed tests stall "
                "while a quick ping looks fine."),
        remediation=("On a 4G/5G line this usually points to a weak or overloaded cell: check the "
                     "modem's signal (SINR) on its card under Hardware, try another band or a better "
                     "position for the modem. " + _BEYOND_ROUTER_FIX),
        verify_step=_VERIFY,
    ))


# ── Connection setup timing (DNS → TCP → TLS → first byte) ───────────────────

def _issue_samples(timings: List[SetupTiming]) -> Dict[str, List[SetupTiming]]:
    out: Dict[str, List[SetupTiming]] = {}
    for t in timings:
        for issue in ct.classify(t):
            out.setdefault(issue, []).append(t)
    return out


def _example(samples: List[SetupTiming], phase: str, word: str = "Slowest") -> str:
    def _len(t: SetupTiming) -> float:
        v = getattr(t, phase)
        return float("inf") if v is None else v
    worst = max(samples, key=_len)
    return f"{word}: {worst.host} at {_hms(worst.ts)} — {ct.format_timing(worst)}."


def _syn_breakdown(samples: List[SetupTiming]) -> str:
    counts: Dict[int, int] = {}
    failed = 0
    for t in samples:
        if t.tcp_phase is None:
            failed += 1
        else:
            n = ct.lost_syns(t.tcp_phase)
            counts[n] = counts.get(n, 0) + 1
    late = {1: "about 1 s", 2: "about 3 s", 3: "about 7 s", 4: "15 s or more"}
    parts = [f"{c} lost {n} SYN{'s' if n != 1 else ''} ({late[n]} late)"
             for n, c in sorted(counts.items())]
    if failed:
        parts.append(f"{failed} did not connect within {int(ct.CONNECT_TIMEOUT_S)} s")
    return ", ".join(parts)


def _setup_findings(res: WatchResult, findings: List[CorrelatedFinding]) -> None:
    timings = res.setup_timings
    n = len(timings)
    if not n:
        return
    by_issue = _issue_samples(timings)

    def _hit(issue: str) -> Optional[List[SetupTiming]]:
        hits = by_issue.get(issue, [])
        return hits if len(hits) >= SETUP_MIN_HITS else None

    dns = _hit(ct.ISSUE_DNS)
    if dns:
        direct = res.direct_dns_server or "your configured direct DNS server"
        findings.append(CorrelatedFinding(
            source="Connection Watch", category=CAT_SETUP_DNS, severity=MEDIUM,
            headline="Looking up website names is sometimes slow",
            detail=(f"{len(dns)} of {n} timed connections waited "
                    f"{ct.DNS_SLOW_MS / 1000:.1f} s or more for the name lookup (DNS) before "
                    "they could even start connecting. Every new website or app server pays "
                    f"that wait. {_example(dns, 'dns_phase')}"),
            remediation=(f"Try a different DNS server — for example {direct} — on the router or "
                         "on this device, then run this check again. If your DNS server is the "
                         "router itself, restarting the router often helps."),
            verify_step=_VERIFY,
        ))

    syn = _hit(ct.ISSUE_SYN)
    if syn:
        sentence = (f"Connection setup timing agrees: {len(syn)} of {n} timed connections lost "
                    f"at least one SYN — {_syn_breakdown(syn)}. {_example(syn, 'tcp_phase')}")
        existing = next((f for f in findings if f.category in (CAT_TCP, CAT_TCP_SLOW)), None)
        if existing is not None:
            existing.detail += "\n\n" + sentence
        else:
            findings.append(CorrelatedFinding(
                source="Connection Watch", category=CAT_SETUP_SYN, severity=MEDIUM,
                headline="New connections stall while opening — their first packets get lost",
                detail=("Name lookups were quick, but opening the connection itself took a second "
                        "or more: the first packet (SYN) was lost and had to be sent again. "
                        "Retries happen after 1, 3, 7 and 15 s, so a page waits that long. "
                        + sentence[0].lower() + sentence[1:]),
                remediation=_BEYOND_ROUTER_FIX,
                verify_step=_VERIFY,
            ))

    tls = _hit(ct.ISSUE_TLS)
    if tls:
        findings.append(CorrelatedFinding(
            source="Connection Watch", category=CAT_SETUP_TLS, severity=MEDIUM,
            headline="Secure connections stall during the handshake",
            detail=(f"{len(tls)} of {n} timed connections opened quickly but then waited a "
                    "second or more for the encrypted (TLS) handshake — packets were lost after "
                    "the connection was already open. The same loss stalls downloads and video "
                    f"part-way. {_example(tls, 'tls_phase')}"),
            remediation=("If you use a VPN, or security software that inspects HTTPS, test once "
                         "without it. Otherwise this is packet loss on the line: "
                         + _BEYOND_ROUTER_FIX),
            verify_step=_VERIFY,
        ))

    refused = _hit(ct.ISSUE_REFUSED)
    if refused:
        findings.append(CorrelatedFinding(
            source="Connection Watch", category=CAT_SETUP_REFUSED, severity=MEDIUM,
            headline="Secure connections are refused",
            detail=(f"{len(refused)} of {n} timed connections opened at once, and then the encrypted "
                    "(TLS) handshake was turned down within a second. That is no packet loss, so "
                    "the line is not the cause: something answers in place of the website, or its "
                    f"certificate does not match this device's clock. {_example(refused, 'tls_phase', 'Example')}"),
            remediation=("Check the date and time of this device. If you use a VPN, or security "
                         "software that inspects HTTPS, test once without it. On a guest network "
                         "open a browser first: a sign-in page may be waiting."),
            verify_step=_VERIFY,
        ))

    server = _hit(ct.ISSUE_SERVER)
    if server:
        findings.append(CorrelatedFinding(
            source="Connection Watch", category=CAT_SETUP_SERVER, severity=LOW,
            headline="Some websites were slow to answer",
            detail=(f"{len(server)} of {n} timed connections opened in good time, but the "
                    "website then took over a second to send its first byte. That wait is on "
                    f"the website's side, not your connection. {_example(server, 'ttfb_phase')}"),
            remediation=("Nothing to fix on your network for this one. If it is always the same "
                         "website, the problem is that website."),
            verify_step=_VERIFY,
        ))


_ISSUE_SHORT = {ct.ISSUE_DNS: "slow DNS", ct.ISSUE_SYN: "SYN lost",
                ct.ISSUE_TLS: "TLS stall", ct.ISSUE_REFUSED: "TLS refused",
                ct.ISSUE_SERVER: "slow server"}


def _setup_lines(timings: List[SetupTiming], limit: int = 10) -> List[str]:
    def _med(phase: str) -> str:
        vals = [v for v in (getattr(t, phase) for t in timings) if v is not None]
        return ct.fmt_ms(statistics.median(vals)) if vals else "—"
    lines = [f"Connection setup: {len(timings)} timed (DNS → TCP → TLS → first byte) · median "
             f"DNS {_med('dns_phase')} · TCP {_med('tcp_phase')} · TLS {_med('tls_phase')} · "
             f"first byte {_med('ttfb_phase')}"]
    slow = [(t, ct.classify(t)) for t in timings]
    slow = [(t, issues) for t, issues in slow if issues]
    for t, issues in slow[:limit]:
        lines.append(f"  {_hms(t.ts)} {t.host:<20} {ct.format_timing(t)}  "
                     f"({', '.join(_ISSUE_SHORT[i] for i in issues)})")
    if len(slow) > limit:
        lines.append(f"  …and {len(slow) - limit} more slow setups")
    return lines


def _lost_syn_sentence(attempts: int, retried: int, failed: int) -> str:
    pct = round(100 * (retried + failed) / attempts) if attempts else 0
    return (f"{pct}% of connections lost their first packet (SYN) at least once: "
            f"{retried} of {attempts} connected about 1 s late on a retry and {failed} did not "
            f"connect within {int(TCP_TIMEOUT_S)} s. A web page opens 50–100 connections, so "
            "several stall on every page load even when a speed test looks fast.")


def format_timeline(res: WatchResult) -> str:
    """Technical, layer-by-layer timeline of the watch (for logs and exports)."""
    lines = [f"Connection watch: {len(res.rounds)} rounds over {_duration_text(res.duration_s)}, "
             f"{res.failed_rounds} failed"
             + (" (stopped early)" if res.stopped_early else "")]
    setup = [f"gateway {res.gateway_ip or 'unknown'}",
             (f"modem {res.modem_host}" + (f":{res.modem_port}" if res.modem_port else ""))
             if res.modem_host else "modem not found",
             f"DNS {res.dns_server or 'system'} vs {res.direct_dns_server or '—'}"]
    if res.tcp_targets:
        setup.append("TCP 443 to " + ", ".join(res.tcp_targets) + " (majority must connect)")
    lines.append(" · ".join(setup))
    attempts, retried, failed = res.connect_stats()
    if attempts:
        lost_pct = 100.0 * (retried + failed) / attempts
        lines.append(f"TCP connects: {attempts} · lost-SYN rate {lost_pct:.0f}% "
                     f"({retried} retried, ≥{int(SYN_RETRY_MS)} ms · {failed} not connected "
                     f"within {int(TCP_TIMEOUT_S)} s)")
    if res.setup_timings:
        lines.extend(_setup_lines(res.setup_timings))
    load_line = _load_line(res)
    if load_line:
        lines.append(load_line)
    if res.untestable:
        lines.append("Not testable (never answered while the path beyond worked): "
                     + ", ".join(sorted(res.untestable)))
    if not res.episodes:
        lines.append("No drops.")
    by_drop = {r.episode_ts: r for r in mc.drop_readings(res)}
    for e in res.episodes:
        lines.append(f"{_episode_line(e):<28} {_LAYER_SHORT[e.layer]}")
        if e.start_ts in by_drop:
            lines.append(f"    modem: {mc.format_drop_reading(by_drop[e.start_ts])}")
    return "\n".join(lines)


def modem_lines(res: WatchResult) -> List[str]:
    """'HH:MM:SS <what failed> — <modem reading> (reading N s before)' per drop."""
    return [f"{_hms(r.episode_ts)} {_LAYER_SHORT[r.layer]} — {mc.format_drop_reading(r)}"
            for r in mc.drop_readings(res)]
