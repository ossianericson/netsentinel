"""
modules/speed_drop_detector.py — flags a speed test result that is a severe
relative drop against the user's own recent typical download speed.

The absolute-threshold check in modules/root_cause_correlator.py only fires
below 5 Mbps. A user whose line normally does ~740 Mbps but drops to ~94 Mbps
never crosses that floor, yet the drop is actionable. This module compares
the latest download speed against the median of recent prior tests and
classifies the relative drop.

Architecture rules
-------------------
  • Pure Python — no PyQt6, no ui/ imports (ARCH RULE 3).
  • No DB access — caller supplies prior download speeds already queried.

It also picks the download evidence Network Grade and the ISP report quote
(latest_download_evidence): a real Speed Test, never the Health Check's 2 MB probe,
which reads ~60 Mbps on a ~490 Mbps line (product-surface audit, step 3a).
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Tuple

from modules.speed_tester_backends import is_failed_speed_test

# A Speed Test older than this says nothing about the line today.
EVIDENCE_MAX_AGE_DAYS = 7.0

# Without a plan speed, a test is compared with the median of the newest
# REFERENCE_TESTS successful tests no older than REFERENCE_MAX_AGE_DAYS
# (product-surface audit, step 3b).
REFERENCE_TESTS = 10
REFERENCE_MAX_AGE_DAYS = 90.0
REFERENCE_MIN_TESTS = 3


@dataclass
class DownloadEvidence:
    """One successful Speed Test, as quoted by the grade and the ISP report."""
    mbps: float
    ts: float
    server_name: str
    server_city: str


def latest_download_evidence(
    points: Iterable,
    now: float,
    *,
    max_age_days: float = EVIDENCE_MAX_AGE_DAYS,
) -> Optional[DownloadEvidence]:
    """The newest successful Speed Test no older than ``max_age_days``, or None.

    ``points`` are SpeedTestPoint rows in any order; failed tests (nothing measured)
    are never evidence."""
    cutoff = now - max_age_days * 86400.0
    ok = [p for p in points
          if p.ts >= cutoff and not is_failed_speed_test(p.download_mbps, p.ping_ms)]
    if not ok:
        return None
    p = max(ok, key=lambda q: q.ts)
    return DownloadEvidence(mbps=p.download_mbps, ts=p.ts,
                            server_name=p.server_name or "", server_city=p.server_city or "")


@dataclass
class ServerMedian:
    server_name: str
    median_mbps: float
    tests: int


def server_medians(points: Iterable, now: float, *, days: float = 30.0) -> List[ServerMedian]:
    """Median download per test server over the last ``days``, most-tested server first.

    Results from different servers are not comparable (169 vs 488 Mbps six minutes apart
    on one line), so the ISP report quotes each server on its own."""
    cutoff = now - days * 86400.0
    by_server: dict = {}
    for p in points:
        if p.ts >= cutoff and not is_failed_speed_test(p.download_mbps, p.ping_ms):
            by_server.setdefault(p.server_name or "Unknown server", []).append(p.download_mbps)
    rows = [ServerMedian(name, _median(v), len(v)) for name, v in by_server.items()]
    return sorted(rows, key=lambda r: (-r.tests, r.server_name))


# A server's own tests replace the all-server comparison once it has this many
# (product-surface audit, step 3d).
SAME_SERVER_MIN_TESTS = 3
# evaluate_speed_drop() needs this many prior tests before it judges a drop.
DROP_MIN_SAMPLES = 4


def same_server_points(points: Iterable, server_name: str, *,
                       min_tests: int = SAME_SERVER_MIN_TESTS) -> Tuple[list, bool]:
    """``(tests on server_name, True)`` when it has at least ``min_tests`` of them,
    else ``(every test, False)`` — the comparison then spans all servers, as before."""
    pts = list(points)
    if server_name:
        same = [p for p in pts if (p.server_name or "") == server_name]
        if len(same) >= min_tests:
            return same, True
    return pts, False


def reference_server(points: Iterable, pinned: str = "") -> Optional[str]:
    """The server the history chart treats as "yours": the pinned one when it has
    tests among ``points``, else the most-tested one; None without tests."""
    counts: Counter = Counter(p.server_name or "Unknown server" for p in points)
    if not counts:
        return None
    if pinned and counts.get(pinned):
        return pinned
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]


@dataclass
class DownloadReference:
    """What a Speed Test is compared with: the plan speed, or the user's usual speed."""
    mbps: float
    kind: str        # "plan" | "median"
    tests: int = 0   # how many tests the median was taken over


def download_reference(
    points: Iterable,
    now: float,
    *,
    plan_mbps: float = 0.0,
    max_age_days: float = REFERENCE_MAX_AGE_DAYS,
    exclude_ts: Optional[float] = None,
) -> Optional[DownloadReference]:
    """The plan speed when set, else the median of the newest REFERENCE_TESTS successful
    tests no older than ``max_age_days`` — None when fewer than REFERENCE_MIN_TESTS.

    ``exclude_ts`` is the test being graded: "your usual speed" is the tests before it,
    so one slow result cannot pull its own baseline down."""
    if plan_mbps > 0:
        return DownloadReference(mbps=float(plan_mbps), kind="plan")
    cutoff = now - max_age_days * 86400.0
    ok = sorted((p for p in points
                 if p.ts >= cutoff and p.ts != exclude_ts
                 and not is_failed_speed_test(p.download_mbps, p.ping_ms)),
                key=lambda p: p.ts, reverse=True)[:REFERENCE_TESTS]
    if len(ok) < REFERENCE_MIN_TESTS:
        return None
    return DownloadReference(mbps=_median([p.download_mbps for p in ok]), kind="median",
                             tests=len(ok))


RESTART_CHECKLIST = [
    "Restart your mesh router/Wi-Fi and wait about 2 minutes",
    "If still slow, restart your 5G modem/ONT",
    "Re-run the speed test",
    "If unchanged, contact your ISP and quote this measurement",
]


@dataclass
class SpeedDropVerdict:
    is_drop: bool
    severity: str  # "" | "Warning" | "High"
    current_mbps: float
    typical_mbps: float
    drop_pct: float
    headline: str
    steps: List[str] = field(default_factory=lambda: list(RESTART_CHECKLIST))


def _median(values: List[float]) -> float:
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2 == 1:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def evaluate_speed_drop(
    current_mbps: float,
    prior_downloads: List[float],
    *,
    min_samples: int = DROP_MIN_SAMPLES,
    floor_mbps: float = 25.0,
    warn_pct: float = 50.0,
    high_pct: float = 75.0,
    server_name: str = "",
) -> SpeedDropVerdict:
    """``server_name``: set when ``prior_downloads`` are that server's tests only, so the
    headline says what it compared against."""
    no_drop = SpeedDropVerdict(
        is_drop=False,
        severity="",
        current_mbps=current_mbps,
        typical_mbps=0.0,
        drop_pct=0.0,
        headline="",
        steps=[],
    )

    if current_mbps <= 0 or len(prior_downloads) < min_samples:
        return no_drop

    typical = _median(prior_downloads)
    if typical < floor_mbps:
        return no_drop

    drop_pct = max(0.0, (typical - current_mbps) / typical * 100.0)
    if drop_pct < warn_pct:
        return no_drop

    severity = "High" if drop_pct >= high_pct else "Warning"
    headline = (
        f"Download down {drop_pct:.0f}% — {current_mbps:.0f} Mbps vs "
        f"your usual ~{typical:.0f} Mbps"
        + (f" on {server_name}" if server_name else "")
    )
    return SpeedDropVerdict(
        is_drop=True,
        severity=severity,
        current_mbps=current_mbps,
        typical_mbps=typical,
        drop_pct=drop_pct,
        headline=headline,
        steps=list(RESTART_CHECKLIST),
    )
