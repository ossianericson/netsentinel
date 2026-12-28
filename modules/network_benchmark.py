"""
Network Benchmark — grades your home or small-office network against a
"Perfect Home Network" baseline and returns a letter grade (A–F) with
a plain-English explanation for each graded dimension.

Dimensions graded
─────────────────
  Uptime        — % of pings that succeeded (from LogSummary)
  Latency       — average RTT to gateway and public DNS
  Jitter        — response-time variability (video-call quality proxy)
  DNS Speed     — resolver round-trip time
  Download      — measured download throughput
  Rogue Devices — any HIGH-risk devices on the LAN
  STP Health    — presence of rogue Root Bridge BPDUs
  Storm Level   — broadcast/multicast flood rate

Each dimension is scored 0–100.  The overall grade is the weighted mean.

Thresholds are calibrated to what a well-configured home broadband
connection should achieve — NOT enterprise datacenter standards.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from modules.colours import (
    EXPORT_GREEN_FG, EXPORT_AMBER_FG, EXPORT_RED_FG, EXPORT_NEUTRAL_GRAY,
)


# ── Grade bands ────────────────────────────────────────────────────────────────

def _letter(score: float) -> str:
    if score >= 90: return "A"
    if score >= 80: return "B"
    if score >= 65: return "C"
    if score >= 50: return "D"
    return "F"


def _score_to_color(score: float) -> str:
    """Return a hex colour string matching the score."""
    if score >= 80: return EXPORT_GREEN_FG
    if score >= 60: return EXPORT_AMBER_FG
    return EXPORT_RED_FG


# ── Dimension result ──────────────────────────────────────────────────────────

@dataclass
class DimensionResult:
    name: str
    score: float          # 0–100
    grade: str            # A–F
    color: str
    value_label: str      # e.g. "99.2 %" or "14 ms"
    ideal_label: str      # e.g. "≥ 99.5 %"
    verdict: str          # 1-sentence plain English
    tip: str              # actionable fix if grade < B


@dataclass
class BenchmarkResult:
    overall_score: float
    overall_grade: str
    overall_color: str
    overall_verdict: str
    dimensions: List[DimensionResult] = field(default_factory=list)
    dimensions_total: int = 0
    dimensions_skipped: List[str] = field(default_factory=list)


# ── Dimension scorers ─────────────────────────────────────────────────────────

def _score_uptime(uptime_pct: float) -> DimensionResult:
    # Perfect ≥ 99.5 %; failing below 95 %
    if uptime_pct >= 99.5:
        score = 100.0
    elif uptime_pct >= 98.0:
        score = 85.0
    elif uptime_pct >= 95.0:
        score = 65.0
    elif uptime_pct >= 90.0:
        score = 40.0
    else:
        score = 15.0
    grade = _letter(score)
    color = _score_to_color(score)
    return DimensionResult(
        name="Connection Uptime",
        score=score, grade=grade, color=color,
        value_label=f"{uptime_pct:.1f} %",
        ideal_label="≥ 99.5 %",
        verdict=(
            "Excellent — no meaningful packet loss." if score >= 90 else
            f"Acceptable — {100 - uptime_pct:.1f} % packet loss; occasional drops." if score >= 65 else
            f"Poor — {100 - uptime_pct:.1f} % packet loss is causing regular disconnections."
        ),
        tip=(
            "" if score >= 80 else
            "Check all Ethernet cables for damage. Restart your modem and router. "
            "If drops happen only on Wi-Fi, test with a wired connection to isolate the fault."
        ),
    )


def _score_latency(avg_rtt_ms: float) -> DimensionResult:
    # Ideal ≤ 20 ms for local; ≤ 50 ms for broadband
    if avg_rtt_ms <= 0:
        score = 0.0
        val = "No data"
    elif avg_rtt_ms <= 20:
        score = 100.0
        val = f"{avg_rtt_ms:.0f} ms"
    elif avg_rtt_ms <= 50:
        score = 85.0
        val = f"{avg_rtt_ms:.0f} ms"
    elif avg_rtt_ms <= 100:
        score = 65.0
        val = f"{avg_rtt_ms:.0f} ms"
    elif avg_rtt_ms <= 200:
        score = 40.0
        val = f"{avg_rtt_ms:.0f} ms"
    else:
        score = 15.0
        val = f"{avg_rtt_ms:.0f} ms"
    grade = _letter(score)
    return DimensionResult(
        name="Average Latency",
        score=score, grade=grade, color=_score_to_color(score),
        value_label=val,
        ideal_label="≤ 20 ms",
        verdict=(
            "Excellent latency — well within real-time application requirements." if score >= 90 else
            "Good latency for web browsing and streaming." if score >= 80 else
            "Moderate latency — may affect gaming and video calls." if score >= 50 else
            "High latency — likely to cause noticeable delays and poor call quality."
        ),
        tip=(
            "" if score >= 80 else
            "Connect via Ethernet instead of Wi-Fi. On Wi-Fi, move closer to the router "
            "or switch to the 5 GHz band. High latency to internet test hosts at off-peak hours "
            "may indicate ISP congestion."
        ),
    )


def _score_jitter(jitter_ms: float) -> DimensionResult:
    # Perfect ≤ 5 ms; failing > 30 ms
    if jitter_ms <= 0:
        score = 0.0
        val = "No data"
    elif jitter_ms <= 5:
        score = 100.0
        val = f"{jitter_ms:.1f} ms"
    elif jitter_ms <= 15:
        score = 85.0
        val = f"{jitter_ms:.1f} ms"
    elif jitter_ms <= 30:
        score = 60.0
        val = f"{jitter_ms:.1f} ms"
    else:
        score = 25.0
        val = f"{jitter_ms:.1f} ms"
    grade = _letter(score)
    return DimensionResult(
        name="Jitter (Call Quality)",
        score=score, grade=grade, color=_score_to_color(score),
        value_label=val,
        ideal_label="≤ 5 ms",
        verdict=(
            "Rock-solid — video and voice calls will be clear." if score >= 90 else
            "Acceptable — minor instability; most calls will be fine." if score >= 70 else
            "Noticeable — video calls may stutter or freeze occasionally." if score >= 40 else
            "Severe — jitter this high will cause consistent call quality problems."
        ),
        tip=(
            "" if score >= 80 else
            "Enable QoS (Quality of Service) in your router settings to prioritise call traffic. "
            "Use a wired connection for video calls. Check for other devices running heavy downloads."
        ),
    )


_DNS_BENCHMARK_TIP = (
    "Run the DNS Benchmark (DNS & Stability) to see which resolver answers fastest on your "
    "network, then set it as the DNS server on your router so all devices benefit."
)
_SYSTEM_DNS_FASTEST_TIP = (
    "Your current DNS server was the fastest in the DNS Benchmark, so switching resolvers "
    "will not help. Restart your router, and check whether other devices are slow too."
)


def _dns_tip(dns_results=None) -> str:
    """Advice from the user's own DNS Benchmark — never a fixed public resolver (audit A5).

    A resolver that is blocked or slow on this network must not be recommended, so only a
    resolver that answered here, faster than the system's own DNS, is named.
    """
    answered = [d for d in dns_results or []
                if getattr(d, "latency_ms", -1) > 0 and getattr(d, "status", "") != "FAIL"]
    if not answered:
        return _DNS_BENCHMARK_TIP
    system = next((d for d in answered if d.server == "System DNS"), None)
    others = [d for d in answered if d.server != "System DNS"]
    best = min(others, key=lambda d: d.latency_ms, default=None)
    if best is None or (system is not None and system.latency_ms <= best.latency_ms):
        return _SYSTEM_DNS_FASTEST_TIP if system is not None else _DNS_BENCHMARK_TIP
    ip = getattr(best, "server_ip", "")
    name = best.server if not ip or ip == best.server else f"{best.server} ({ip})"
    return (f"In your DNS Benchmark, {name} answered fastest ({best.latency_ms:.0f} ms). "
            "Set it as the DNS server on your router so all devices benefit.")


def _score_dns(avg_dns_ms: float, dns_results=None) -> DimensionResult:
    # Perfect ≤ 30 ms; failing > 200 ms
    if avg_dns_ms <= 0:
        return DimensionResult(
            name="DNS Response Speed", score=0, grade="F",
            color=EXPORT_RED_FG, value_label="Failed",
            ideal_label="≤ 30 ms",
            verdict="DNS resolution failed — websites will not load even if connectivity works.",
            tip=_dns_tip(dns_results),
        )
    if avg_dns_ms <= 30:
        score = 100.0
    elif avg_dns_ms <= 80:
        score = 85.0
    elif avg_dns_ms <= 150:
        score = 65.0
    else:
        score = 30.0
    grade = _letter(score)
    return DimensionResult(
        name="DNS Response Speed",
        score=score, grade=grade, color=_score_to_color(score),
        value_label=f"{avg_dns_ms:.0f} ms",
        ideal_label="≤ 30 ms",
        verdict=(
            "Fast DNS — websites will load quickly." if score >= 90 else
            "Acceptable DNS speed." if score >= 65 else
            f"Slow DNS ({avg_dns_ms:.0f} ms) — every website visit is delayed waiting for name resolution."
        ),
        tip="" if score >= 80 else _dns_tip(dns_results),
    )


_SLOW_DOWNLOAD_TIP = (
    "Test with a wired connection to separate Wi-Fi from broadband speed. "
    "If wired is also slow, contact your ISP."
)
_NO_BASELINE = (
    "No baseline yet — run 3 Speed Tests, or set your plan speed in Settings → Internet plan."
)


def _score_download_against(mbps: float, reference) -> DimensionResult:
    """Score a Speed Test as a share of the plan speed or the user's usual speed (3b).

    Fixed bands said nothing on a fast line: 214 Mbps on a ~490 Mbps line scored 100."""
    pct = mbps * 100.0 / reference.mbps
    if pct >= 80:
        score = 100.0
    elif pct >= 65:
        score = 92.0
    elif pct >= 50:
        score = 80.0
    elif pct >= 35:
        score = 65.0
    elif pct >= 20:
        score = 40.0
    else:
        score = 15.0
    if reference.kind == "plan":
        of = f"your {reference.mbps:.0f} Mbps plan"
        ideal = "≥ 80 % of plan"
    else:
        of = (f"your usual {reference.mbps:.0f} Mbps "
              f"(median of last {reference.tests} tests)")
        ideal = "≥ 80 % of usual"
    return DimensionResult(
        name="Download Speed",
        score=score, grade=_letter(score), color=_score_to_color(score),
        value_label=f"{mbps:.1f} Mbps",
        ideal_label=ideal,
        verdict=f"{mbps:.0f} Mbps — {pct:.0f} % of {of}",
        tip="" if score >= 70 else _SLOW_DOWNLOAD_TIP,
    )


def _score_download(mbps: float, reference=None) -> DimensionResult:
    # Against the plan or the user's usual speed when known (3b); otherwise against
    # what streaming and calls need, and the verdict says there is no baseline yet.
    if reference is not None and mbps > 0 and reference.mbps > 0:
        return _score_download_against(mbps, reference)
    if mbps <= 0:
        return DimensionResult(
            name="Download Speed", score=0, grade="F",
            color=EXPORT_RED_FG, value_label="Not measured",
            ideal_label="≥ 25 Mbps",
            verdict="Download speed not measured this session.",
            tip="Run the Health Check to measure download speed.",
        )
    if mbps >= 100:
        score = 100.0
    elif mbps >= 50:
        score = 92.0
    elif mbps >= 25:
        score = 80.0
    elif mbps >= 10:
        score = 65.0
    elif mbps >= 5:
        score = 40.0
    else:
        score = 15.0
    grade = _letter(score)
    return DimensionResult(
        name="Download Speed",
        score=score, grade=grade, color=_score_to_color(score),
        value_label=f"{mbps:.1f} Mbps",
        ideal_label="≥ 25 Mbps",
        verdict=(
            "Excellent — plenty of headroom for 4K streaming and multiple users." if score >= 90 else
            "Good — supports HD streaming and video calls." if score >= 70 else
            f"Limited at {mbps:.1f} Mbps — HD streaming and calls may buffer." if score >= 40 else
            f"Very slow at {mbps:.1f} Mbps — barely sufficient for basic browsing."
        ) + " " + _NO_BASELINE,
        tip="" if score >= 70 else _SLOW_DOWNLOAD_TIP,
    )


def _score_device_safety(risk_assessments) -> Optional[DimensionResult]:
    """From Device Risk Score. None (not measured) until it has rated a device."""
    rated = [a for a in risk_assessments or () if not a.insufficient_data]
    if not rated:
        return None
    high_risk_count = sum(a.severity in ("HIGH", "CRITICAL") for a in rated)
    untested = len(risk_assessments) - len(rated)
    score = 100.0 if high_risk_count == 0 else max(0.0, 100.0 - high_risk_count * 25)
    grade = _letter(score)
    return DimensionResult(
        name="Network Device Safety",
        score=score, grade=grade, color=_score_to_color(score),
        value_label=f"{high_risk_count} high-risk device(s)",
        ideal_label="0 high-risk devices",
        verdict=(
            f"Device Risk Score rates none of {len(rated)} device(s) High or Critical." if high_risk_count == 0 else
            f"Device Risk Score rates {high_risk_count} of {len(rated)} device(s) High or Critical."
        ) + (f" {untested} device(s) could not be tested." if untested else ""),
        tip=(
            "" if high_risk_count == 0 else
            "Open Device Risk Score and click a device: it lists what was found and how to fix it."
        ),
    )


def _score_stp(rogue_bpdus: int) -> DimensionResult:
    score = 100.0 if rogue_bpdus == 0 else 20.0
    grade = _letter(score)
    return DimensionResult(
        name="Spanning Tree (STP) Health",
        score=score, grade=grade, color=_score_to_color(score),
        value_label=f"{rogue_bpdus} rogue BPDU source(s)",
        ideal_label="0 rogue bridges",
        verdict=(
            "STP topology is healthy — no rogue Root Bridges detected." if rogue_bpdus == 0 else
            f"{rogue_bpdus} device(s) injecting rogue STP BPDUs. This causes periodic 15–45 s outage cycles."
        ),
        tip=(
            "" if rogue_bpdus == 0 else
            "Disconnect the Ethernet cable from the flagged device (see Rogue Bridge tab). "
            "Mesh nodes should use Wi-Fi backhaul only."
        ),
    )


def _score_storm(storm_level: str, bcast_pps: float) -> DimensionResult:
    if storm_level == "CLEAN":
        score = 100.0
    elif storm_level == "WARNING":
        score = 55.0
    else:  # STORM
        score = 10.0
    grade = _letter(score)
    return DimensionResult(
        name="Broadcast Storm Level",
        score=score, grade=grade, color=_score_to_color(score),
        value_label=f"{bcast_pps:.0f} broadcast pkt/s" if bcast_pps > 0 else storm_level,
        ideal_label="< 50 pkt/s (CLEAN)",
        verdict=(
            "Broadcast traffic is at a healthy level." if score >= 90 else
            f"Elevated broadcast rate ({bcast_pps:.0f} pkt/s) — performance may be affected." if score >= 40 else
            f"Broadcast storm detected ({bcast_pps:.0f} pkt/s) — network is severely congested."
        ),
        tip=(
            "" if score >= 80 else
            "Find the top broadcast source in the Storm Analyser tab. "
            "Restart it, check for firmware updates, or move it to a separate network segment."
        ),
    )


# ── Weights ────────────────────────────────────────────────────────────────────
# Higher weight = more impact on the overall grade
_WEIGHTS = {
    "Connection Uptime":        0.25,
    "Average Latency":          0.15,
    "Jitter (Call Quality)":    0.15,
    "DNS Response Speed":        0.10,
    "Download Speed":            0.10,
    "Network Device Safety":    0.10,
    "Spanning Tree (STP) Health": 0.10,
    "Broadcast Storm Level":    0.05,
}


# Below this many measured checks the grade gives no letter (overall_grade "N/A").
MIN_CHECKS_FOR_GRADE = 4

# The highest overall score (top of C) a grade can have while any check is F.
_GRADE_CAP_ON_FAIL = 79.9


def _join_names(names: List[str]) -> str:
    """'A', 'A and B', 'A, B and C'."""
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


# ── Public API ─────────────────────────────────────────────────────────────────

def grade(
    log_summary=None,
    diag_result=None,
    risk_assessments: Optional[list] = None,
    m2_result: Optional[dict] = None,
    m3_result=None,
    download_evidence=None,
    download_reference=None,
    reachability_hint: bool = True,
) -> BenchmarkResult:
    """
    Grade the network across all available dimensions.

    Parameters (all optional — dimensions with no data score 0 and are noted)
    ─────────────────────────────────────────────────────────────────────────
    log_summary  : LogSummary from network_logger
    diag_result  : DiagnosticsResult from network_diagnostics (latency/DNS fallback only)
    risk_assessments : list of RiskAssessment from risk_scorer.score_devices()
    m2_result    : dict from stp_detector.scan()   {"bpdus": [...], ...}
    m3_result    : StormResult from storm_analyser.scan()
    download_evidence : DownloadEvidence from speed_drop_detector.latest_download_evidence()
        — the only source of Download Speed. The Health Check's 2 MB probe
        (diag_result.download_mbps) is a connectivity check, not a line speed.
    download_reference : DownloadReference from speed_drop_detector.download_reference()
        — the plan speed or the user's usual speed the download is scored against.
        None: fixed bands, and the verdict says there is no baseline yet.
    reachability_hint  : ``experimental/probe_reachability_hint`` (default on): a test
        address this network blocks is left out of the uptime, as the Network Logger's
        Root Cause findings do (modules/probe_reachability.py).
    """
    dims: List[DimensionResult] = []

    # ── Uptime / latency / jitter / DNS from logger ───────────────────────────
    uptime   = getattr(log_summary, "uptime_pct",   -1.0) if log_summary else -1.0
    if log_summary and reachability_hint and uptime >= 0:
        from modules.probe_reachability import uptime_excluding_blocked
        uptime = uptime_excluding_blocked(log_summary).uptime_pct
    avg_rtt  = getattr(log_summary, "avg_rtt_ms",   -1.0) if log_summary else -1.0
    avg_jit  = getattr(log_summary, "avg_jitter_ms",-1.0) if log_summary else -1.0
    avg_dns  = getattr(log_summary, "avg_dns_ms",   -1.0) if log_summary else -1.0

    # Fallback: latency/dns from diagnostics if logger hasn't run long enough
    if avg_rtt <= 0 and diag_result:
        pings = getattr(diag_result, "ping_results", [])
        good = [getattr(p, "rtt_ms", -1) for p in pings if getattr(p, "rtt_ms", -1) > 0]
        avg_rtt = sum(good) / len(good) if good else -1.0
    if avg_dns <= 0 and diag_result:
        dns_res = getattr(diag_result, "dns_results", [])
        good_dns = [getattr(d, "latency_ms", -1) for d in dns_res if getattr(d, "latency_ms", -1) > 0]
        avg_dns = sum(good_dns) / len(good_dns) if good_dns else -1.0

    dl_mbps = getattr(download_evidence, "mbps", -1.0) if download_evidence else -1.0

    if uptime >= 0:
        dims.append(_score_uptime(uptime))
    if avg_rtt > 0:
        dims.append(_score_latency(avg_rtt))
    if avg_jit > 0:
        dims.append(_score_jitter(avg_jit))
    if avg_dns > 0:
        dims.append(_score_dns(avg_dns, getattr(diag_result, "dns_results", None)))
    if dl_mbps > 0:
        dims.append(_score_download(dl_mbps, download_reference))

    # ── Device safety from Device Risk Score ──────────────────────────────────
    safety = _score_device_safety(risk_assessments)
    if safety is not None:
        dims.append(safety)

    # ── STP health from M2 ────────────────────────────────────────────────────
    if m2_result is not None and not m2_result.get("error"):
        bpdus = m2_result.get("bpdus", [])
        rogue = len({getattr(b, "root_mac", "") for b in bpdus if getattr(b, "is_rogue", False)})
        dims.append(_score_stp(rogue))

    # ── Storm from M3 ─────────────────────────────────────────────────────────
    if m3_result is not None:
        storm_level = getattr(m3_result, "storm_level", "UNKNOWN")
        bcast_pps   = getattr(m3_result, "bcast_per_sec", 0.0)
        if storm_level != "UNKNOWN":   # UNKNOWN = the capture did not run
            dims.append(_score_storm(storm_level, bcast_pps))

    if not dims:
        return BenchmarkResult(
            overall_score=0, overall_grade="N/A",
            overall_color=EXPORT_NEUTRAL_GRAY,
            overall_verdict="No scan data available — run at least one scan first.",
        )

    dimensions_total   = len(_WEIGHTS)
    scored_names       = {d.name for d in dims}
    dimensions_skipped = [name for name in _WEIGHTS if name not in scored_names]

    # G1 a — too few checks cannot carry a letter: one passing check once graded "A".
    if len(dims) < MIN_CHECKS_FOR_GRADE:
        verb = "was" if len(dims) == 1 else "were"
        return BenchmarkResult(
            overall_score=0.0, overall_grade="N/A",
            overall_color=EXPORT_NEUTRAL_GRAY,
            overall_verdict=(
                f"Only {len(dims)} of {dimensions_total} checks {verb} measured "
                f"({_join_names([d.name for d in dims])}). A grade needs at least "
                f"{MIN_CHECKS_FOR_GRADE}, so none is given. Run the checks below, "
                "then grade again."
            ),
            dimensions=dims,
            dimensions_total=dimensions_total,
            dimensions_skipped=dimensions_skipped,
        )

    # ── Weighted overall score ────────────────────────────────────────────────
    total_weight  = sum(_WEIGHTS.get(d.name, 0.05) for d in dims)
    weighted_sum  = sum(d.score * _WEIGHTS.get(d.name, 0.05) for d in dims)
    overall_score = weighted_sum / total_weight if total_weight > 0 else 0

    # A failing check cannot be averaged away (trust week, D7): with the weighted
    # mean alone, a rogue STP root bridge (weight 0.10) still graded the network A
    # with "No action required", and STP + storm failing together read "Good
    # network health. Minor improvement possible". Any F caps the grade at C.
    failed = [d for d in dims if d.grade == "F"]
    if failed:
        overall_score = min(overall_score, _GRADE_CAP_ON_FAIL)

    grade_letter = _letter(overall_score)
    color        = _score_to_color(overall_score)

    if failed:
        verdict = (
            f"Needs attention: {_join_names([d.name for d in failed[:3]])} failed. "
            f"{failed[0].verdict}"
        )
    elif grade_letter == "A":
        verdict = "No action required."
    elif grade_letter == "B":
        worst = min(dims, key=lambda d: d.score)
        verdict = (
            f"Good network health. Minor improvement possible: {worst.name} "
            f"scored {worst.grade} — {worst.verdict}"
        )
    elif grade_letter == "C":
        worst = min(dims, key=lambda d: d.score)
        verdict = (
            f"Average performance. Your {worst.name} is the weakest point "
            f"({worst.value_label}). {worst.tip}"
        )
    else:
        failing = [d for d in dims if d.grade in ("D", "F")]
        names   = ", ".join(d.name for d in failing[:3])
        verdict = (
            f"Network needs attention. Critical issues: {names}. "
            "See individual grades below for fix steps."
        )

    # G1 b — never claim more coverage than was measured.
    if dimensions_skipped:
        missing = (
            f"{_join_names(dimensions_skipped)} were not measured, so this grade says "
            "nothing about them."
        )
        if grade_letter == "A":
            verdict = f"A on {len(dims)} of {dimensions_total} checks. {missing}"
        else:
            verdict = (f"{grade_letter} on {len(dims)} of {dimensions_total} checks. "
                       f"{verdict} {missing}")
    elif grade_letter == "A":
        verdict = f"A on all {dimensions_total} checks. {verdict}"

    return BenchmarkResult(
        overall_score=round(overall_score, 1),
        overall_grade=grade_letter,
        overall_color=color,
        overall_verdict=verdict,
        dimensions=dims,
        dimensions_total=dimensions_total,
        dimensions_skipped=dimensions_skipped,
    )
