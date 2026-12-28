"""One failing check caps the Network Grade at C (trust week, D7).

v2.8.0 graded by weighted mean only, so a rogue STP root bridge — the outage
NetSentinel exists to catch — still produced "A … No action required", and STP
plus a broadcast storm failing together read "B: Good network health".
"""
from __future__ import annotations

from types import SimpleNamespace as N

import pytest

from modules.network_benchmark import grade

GOOD_LOG = N(uptime_pct=100.0, avg_rtt_ms=10.0, avg_jitter_ms=2.0, avg_dns_ms=10.0,
             total_pings=1000, entries=[], failed_pings=0)
ROGUE_STP = {"bpdus": [N(is_rogue=True)]}
CLEAN_STP = {"bpdus": [N(is_rogue=False)]}
STORM = N(storm_level="STORM", bcast_per_sec=900.0)
CLEAN = N(storm_level="CLEAN", bcast_per_sec=5.0)


def _rated(*severities):
    return [N(severity=s, insufficient_data=False) for s in severities]


def _grade(m2, m3):
    return grade(log_summary=GOOD_LOG, risk_assessments=_rated("INFO"),
                 m2_result=m2, m3_result=m3, reachability_hint=False)


def test_everything_healthy_is_still_an_a():
    r = _grade(CLEAN_STP, CLEAN)
    assert r.overall_grade == "A"


@pytest.mark.parametrize("m2, m3, failing", [
    (ROGUE_STP, CLEAN, ["Spanning Tree (STP) Health"]),
    (CLEAN_STP, STORM, ["Broadcast Storm Level"]),
    (ROGUE_STP, STORM, ["Spanning Tree (STP) Health", "Broadcast Storm Level"]),
])
def test_a_failing_check_caps_the_grade_and_leads_the_verdict(m2, m3, failing):
    r = _grade(m2, m3)
    assert r.overall_grade == "C"
    assert "Needs attention" in r.overall_verdict
    assert "No action required" not in r.overall_verdict
    assert "Good network health" not in r.overall_verdict
    for name in failing:
        assert name in r.overall_verdict


def test_cap_never_raises_a_grade():
    """Already below C: the cap leaves the lower score alone."""
    bad_log = N(uptime_pct=50.0, avg_rtt_ms=400.0, avg_jitter_ms=100.0, avg_dns_ms=900.0,
                total_pings=1000, entries=[], failed_pings=500)
    r = grade(log_summary=bad_log, risk_assessments=_rated(*["HIGH"] * 4),
              m2_result=ROGUE_STP, m3_result=STORM, reachability_hint=False)
    assert r.overall_grade in ("D", "F")
