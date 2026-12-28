"""
Tests for modules/network_benchmark.py

Verifies grading logic, dimension scoring, weighted aggregation,
and graceful handling of missing/partial data.

No network, no file I/O, no GUI required.
"""

import sys
import os
import types
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from modules.network_benchmark import grade, _letter, BenchmarkResult, _WEIGHTS


# ── _letter() ─────────────────────────────────────────────────────────────────

class TestLetterGrade:
    @pytest.mark.parametrize("score,expected", [
        (100, "A"), (90, "A"), (89, "B"), (80, "B"),
        (79, "C"), (65, "C"), (64, "D"), (50, "D"),
        (49, "F"), (0, "F"),
    ])
    def test_boundaries(self, score, expected):
        assert _letter(score) == expected


# ── grade() with no data ──────────────────────────────────────────────────────

class TestGradeNoData:
    def test_returns_benchmark_result(self):
        result = grade()
        assert isinstance(result, BenchmarkResult)

    def test_no_data_grade_na(self):
        result = grade()
        assert result.overall_grade == "N/A"

    def test_no_data_has_verdict(self):
        result = grade()
        assert len(result.overall_verdict) > 0

    def test_no_data_empty_dimensions(self):
        result = grade()
        assert result.dimensions == []


# ── Helpers to build mock data objects ───────────────────────────────────────

def _log_summary(uptime=99.5, avg_rtt=15.0, avg_jitter=3.0, avg_dns=25.0):
    obj = types.SimpleNamespace(
        uptime_pct=uptime,
        avg_rtt_ms=avg_rtt,
        avg_jitter_ms=avg_jitter,
        avg_dns_ms=avg_dns,
        outages=[],
    )
    return obj


def _diag_result(download_mbps=100.0):
    return types.SimpleNamespace(
        download_mbps=download_mbps,
        ping_results=[],
        dns_results=[],
        trace_hops=[],
    )


def _evidence(mbps, server="Telenor AB"):
    from modules.speed_drop_detector import DownloadEvidence
    return DownloadEvidence(mbps=mbps, ts=1_800_000_000.0, server_name=server,
                            server_city="Stockholm")


def _assessments(high=0):
    """What Device Risk Score gives for a home with 5 devices, *high* of them HIGH."""
    return [types.SimpleNamespace(severity="HIGH" if i < high else "INFO", insufficient_data=False)
            for i in range(5)]


def _m2_result(rogue_bpdus=0):
    bpdus = []
    for _ in range(rogue_bpdus):
        bpdus.append(types.SimpleNamespace(is_rogue=True))
    return {"bpdus": bpdus}


def _m3_result(level="CLEAN", bcast_pps=10.0):
    return types.SimpleNamespace(storm_level=level, bcast_per_sec=bcast_pps)


# ── Perfect network → grade A ─────────────────────────────────────────────────

class TestPerfectNetwork:
    def setup_method(self):
        self.result = grade(
            log_summary=_log_summary(uptime=99.9, avg_rtt=10.0, avg_jitter=2.0, avg_dns=20.0),
            download_evidence=_evidence(200.0),
            risk_assessments=_assessments(high=0),
            m2_result=_m2_result(rogue_bpdus=0),
            m3_result=_m3_result(level="CLEAN", bcast_pps=5.0),
        )

    def test_grade_is_a(self):
        assert self.result.overall_grade == "A"

    def test_score_above_90(self):
        assert self.result.overall_score >= 90

    def test_has_dimensions(self):
        assert len(self.result.dimensions) > 0

    def test_all_dimensions_are_a_or_b(self):
        for d in self.result.dimensions:
            assert d.grade in ("A", "B"), f"{d.name} got {d.grade}"


# ── Degraded network → lower grades ──────────────────────────────────────────

class TestDegradedNetwork:
    def test_high_packet_loss_degrades_grade(self):
        result = grade(log_summary=_log_summary(uptime=80.0))
        uptime_dim = next(d for d in result.dimensions if d.name == "Connection Uptime")
        assert uptime_dim.grade in ("D", "F")

    def test_high_latency_degrades_grade(self):
        result = grade(log_summary=_log_summary(avg_rtt=250.0))
        latency_dim = next(d for d in result.dimensions if d.name == "Average Latency")
        assert latency_dim.grade in ("D", "F")

    def test_rogue_device_degrades_grade(self):
        result = grade(risk_assessments=_assessments(high=2))
        safety_dim = next(d for d in result.dimensions if d.name == "Network Device Safety")
        assert safety_dim.grade in ("D", "F")

    def test_rogue_bpdu_gets_low_score(self):
        result = grade(m2_result=_m2_result(rogue_bpdus=1))
        stp_dim = next(d for d in result.dimensions if "STP" in d.name)
        assert stp_dim.score <= 25

    def test_broadcast_storm_degrades_grade(self):
        result = grade(m3_result=_m3_result(level="STORM", bcast_pps=5000.0))
        storm_dim = next(d for d in result.dimensions if "Storm" in d.name)
        assert storm_dim.grade in ("D", "F")

    def test_slow_dns_degrades_grade(self):
        result = grade(log_summary=_log_summary(avg_dns=300.0))
        dns_dim = next(d for d in result.dimensions if "DNS" in d.name)
        assert dns_dim.grade in ("D", "F")

    def test_slow_download_degrades_grade(self):
        result = grade(download_evidence=_evidence(2.0))
        dl_dim = next(d for d in result.dimensions if "Download" in d.name)
        assert dl_dim.grade in ("D", "F")


# ── DimensionResult fields ────────────────────────────────────────────────────

class TestDimensionFields:
    def test_each_dimension_has_all_fields(self):
        result = grade(
            log_summary=_log_summary(),
            download_evidence=_evidence(100.0),
            risk_assessments=_assessments(),
        )
        for d in result.dimensions:
            assert d.name
            assert d.grade in ("A", "B", "C", "D", "F")
            assert 0 <= d.score <= 100
            assert d.color.startswith("#")
            assert d.value_label
            assert d.ideal_label
            assert d.verdict

    def test_tip_empty_for_good_grades(self):
        result = grade(
            log_summary=_log_summary(uptime=99.9, avg_rtt=10.0, avg_jitter=2.0, avg_dns=20.0),
            download_evidence=_evidence(200.0),
        )
        for d in result.dimensions:
            if d.grade in ("A", "B"):
                assert d.tip == "", f"{d.name} grade {d.grade} should have empty tip"


# ── Partial data (only some modules run) ─────────────────────────────────────

class TestPartialData:
    def test_only_log_summary(self):
        result = grade(log_summary=_log_summary())
        assert len(result.dimensions) >= 3  # uptime, latency, jitter, dns
        assert result.overall_grade != "N/A"

    def test_only_risk_assessments(self):
        result = grade(risk_assessments=_assessments(high=0))
        assert len(result.dimensions) == 1
        assert result.dimensions[0].name == "Network Device Safety"

    def test_overall_score_is_float(self):
        result = grade(log_summary=_log_summary())
        assert isinstance(result.overall_score, float)


# ── Coverage awareness (L3 / not_testable) ───────────────────────────────────

class TestCoverageAwareness:
    def test_no_data_leaves_coverage_fields_at_default(self):
        """The all-empty branch (line ~410) is explicitly untouched by this feature."""
        result = grade()
        assert result.dimensions_total == 0
        assert result.dimensions_skipped == []

    def test_full_coverage_has_no_skipped_dimensions(self):
        result = grade(
            log_summary=_log_summary(),
            download_evidence=_evidence(100.0),
            risk_assessments=_assessments(),
            m2_result=_m2_result(),
            m3_result=_m3_result(),
        )
        assert result.dimensions_total == len(_WEIGHTS)
        assert result.dimensions_skipped == []
        assert "checks available" not in result.overall_verdict

    def test_partial_coverage_lists_skipped_dimension_names(self):
        result = grade(risk_assessments=_assessments(high=0))
        assert result.dimensions_total == len(_WEIGHTS)
        assert set(result.dimensions_skipped) == set(_WEIGHTS) - {"Network Device Safety"}

    def test_partial_coverage_verdict_names_what_was_not_measured(self):
        """G1 b — replaced the old "A — N of 8 checks available (...)" prefix."""
        result = grade(
            log_summary=_log_summary(avg_jitter=-1.0),
            risk_assessments=_assessments(), m2_result=_m2_result(), m3_result=_m3_result(),
        )
        assert result.overall_verdict == (
            "A on 6 of 8 checks. Jitter (Call Quality) and Download Speed were not measured, "
            "so this grade says nothing about them."
        )


# ── G1 a/b (product-surface audit 2026-12-08): coverage floor and honest verdicts ──

def _six_of_eight():
    """The owner's 2026-12-05 10:08 grade: everything but jitter and download."""
    return grade(
        log_summary=_log_summary(avg_jitter=-1.0),
        risk_assessments=_assessments(), m2_result=_m2_result(), m3_result=_m3_result(),
    )


class TestCoverageFloor:
    def test_one_of_eight_gives_no_letter(self):
        """The owner's 2026-07-22 grades: only Network Device Safety ran."""
        result = grade(risk_assessments=_assessments())
        assert result.overall_grade == "N/A"
        assert result.overall_score == 0
        assert result.overall_verdict == (
            "Only 1 of 8 checks was measured (Network Device Safety). A grade needs at "
            "least 4, so none is given. Run the checks below, then grade again."
        )

    def test_below_floor_still_lists_what_ran_and_what_did_not(self):
        result = grade(risk_assessments=_assessments())
        assert [d.name for d in result.dimensions] == ["Network Device Safety"]
        assert len(result.dimensions_skipped) == 7
        assert result.dimensions_total == 8

    def test_three_of_eight_names_them_in_plural(self):
        result = grade(risk_assessments=_assessments(), m2_result=_m2_result(), m3_result=_m3_result())
        assert result.overall_grade == "N/A"
        assert result.overall_verdict.startswith(
            "Only 3 of 8 checks were measured (Network Device Safety, "
            "Spanning Tree (STP) Health and Broadcast Storm Level). A grade needs at least 4"
        )

    def test_exactly_four_of_eight_gets_a_letter(self):
        """The owner's 2026-07-24 grade sat exactly on the floor."""
        result = grade(log_summary=_log_summary(avg_jitter=-1.0), risk_assessments=_assessments())
        assert len(result.dimensions) == 4
        assert result.overall_grade == "A"
        assert result.overall_verdict == (
            "A on 4 of 8 checks. Jitter (Call Quality), Download Speed, Spanning Tree (STP) "
            "Health and Broadcast Storm Level were not measured, so this grade says nothing "
            "about them."
        )

    def test_six_of_eight_a(self):
        result = _six_of_eight()
        assert result.overall_grade == "A"
        assert result.overall_score == 100
        assert "all measured dimensions" not in result.overall_verdict

    def test_all_eight_a(self):
        result = grade(
            log_summary=_log_summary(uptime=99.9, avg_rtt=10.0, avg_jitter=2.0, avg_dns=20.0),
            download_evidence=_evidence(200.0),
            risk_assessments=_assessments(), m2_result=_m2_result(), m3_result=_m3_result(),
        )
        assert result.overall_grade == "A"
        assert result.overall_verdict == "A on all 8 checks. No action required."

    def test_lower_grade_keeps_its_wording_with_coverage_added(self):
        result = grade(
            log_summary=_log_summary(uptime=95.0, avg_rtt=120.0, avg_jitter=-1.0, avg_dns=150.0),
            risk_assessments=_assessments(high=1),
        )
        assert result.overall_grade in ("B", "C", "D", "F")
        assert result.overall_verdict.startswith(f"{result.overall_grade} on 4 of 8 checks. ")
        assert "were not measured" in result.overall_verdict

    def test_lower_grade_with_full_coverage_is_unprefixed(self):
        result = grade(
            log_summary=_log_summary(uptime=95.0, avg_rtt=120.0, avg_jitter=20.0, avg_dns=150.0),
            download_evidence=_evidence(20.0),
            risk_assessments=_assessments(high=1), m2_result=_m2_result(), m3_result=_m3_result(),
        )
        assert result.overall_grade in ("B", "C", "D", "F")
        assert " of 8 checks" not in result.overall_verdict


# ── 3a: Download is graded from a Speed Test, never the Health Check probe ─────


class TestDownloadEvidence:
    def test_health_check_probe_alone_does_not_grade_download(self):
        # The 2 MB probe reads ~60 Mbps on a ~490 Mbps line: it is not a speed test.
        result = grade(log_summary=_log_summary(), diag_result=_diag_result(download_mbps=60.0))
        assert not any(d.name == "Download Speed" for d in result.dimensions)
        assert "Download Speed" in result.dimensions_skipped

    def test_speed_test_evidence_grades_download(self):
        result = grade(log_summary=_log_summary(), diag_result=_diag_result(download_mbps=60.0),
                       download_evidence=_evidence(214.6))
        dl = next(d for d in result.dimensions if d.name == "Download Speed")
        assert dl.value_label == "214.6 Mbps"


# ── 3b: Download is scored against the plan or the user's usual speed ────────


def _reference(mbps, kind="median", tests=7):
    from modules.speed_drop_detector import DownloadReference
    return DownloadReference(mbps=mbps, kind=kind, tests=tests)


def _download_dim(evidence_mbps, reference):
    result = grade(log_summary=_log_summary(), download_evidence=_evidence(evidence_mbps),
                   download_reference=reference)
    return next(d for d in result.dimensions if d.name == "Download Speed")


class TestDownloadAgainstReference:
    def test_owner_12_05_test_scores_65_against_the_usual_speed(self):
        dl = _download_dim(214.56, _reference(486.3, tests=7))
        assert dl.score == 65
        assert dl.value_label == "214.6 Mbps"
        assert dl.verdict == "215 Mbps — 44 % of your usual 486 Mbps (median of last 7 tests)"

    @pytest.mark.parametrize("pct,score", [
        (100, 100), (80, 100), (79.9, 92), (65, 92), (64.9, 80), (50, 80),
        (49.9, 65), (35, 65), (34.9, 40), (20, 40), (19.9, 15), (1, 15),
    ])
    def test_bands_are_percent_of_the_reference(self, pct, score):
        assert _download_dim(pct * 5.0, _reference(500.0)).score == score

    def test_plan_reference_names_the_plan(self):
        dl = _download_dim(214.56, _reference(500.0, kind="plan", tests=0))
        assert dl.verdict == "215 Mbps — 43 % of your 500 Mbps plan"
        assert dl.ideal_label == "≥ 80 % of plan"

    def test_without_a_reference_fixed_bands_and_the_verdict_says_no_baseline(self):
        dl = _download_dim(214.56, None)
        assert dl.score == 100
        assert dl.verdict.endswith(
            "No baseline yet — run 3 Speed Tests, or set your plan speed in "
            "Settings → Internet plan.")


# ── A5: the DNS tip comes from the user's own DNS Benchmark, never a fixed resolver ──

_PUBLIC_RESOLVERS = ("1.1.1.1", "8.8.8.8", "9.9.9.9", "208.67.222.222")


def _dns_row(server, ip, ms, status="OK"):
    from modules.network_diagnostics import DnsResult
    return DnsResult(server=server, domain="www.google.com", latency_ms=ms,
                     resolved_ip="203.0.113.7", status=status, server_ip=ip)


def _diag(*rows):
    return types.SimpleNamespace(ping_results=[], dns_results=list(rows))


def _dns_dim(result):
    return next(d for d in result.dimensions if "DNS" in d.name)


class TestDnsTipFromOwnBenchmark:
    def test_names_the_fastest_resolver_that_beat_system_dns(self):
        diag = _diag(_dns_row("System DNS", "", 260.0, "SLOW"),
                     _dns_row("Cloudflare", "1.1.1.1", 180.0),
                     _dns_row("Quad9", "9.9.9.9", 140.0),
                     _dns_row("Google", "8.8.8.8", -1.0, "FAIL"))
        tip = _dns_dim(grade(diag_result=diag)).tip
        assert "Quad9 (9.9.9.9)" in tip
        assert "140 ms" in tip
        assert "Cloudflare" not in tip and "Google" not in tip

    def test_custom_resolver_is_named_once(self):
        diag = _diag(_dns_row("System DNS", "", 300.0, "SLOW"),
                     _dns_row("223.5.5.5", "223.5.5.5", 120.0))
        tip = _dns_dim(grade(diag_result=diag)).tip
        assert "223.5.5.5" in tip and "223.5.5.5 (223.5.5.5)" not in tip

    def test_system_dns_already_fastest_recommends_no_resolver(self):
        diag = _diag(_dns_row("System DNS", "", 120.0),
                     _dns_row("Cloudflare", "1.1.1.1", 160.0))
        tip = _dns_dim(grade(diag_result=diag)).tip
        assert tip and not any(ip in tip for ip in _PUBLIC_RESOLVERS)

    @pytest.mark.parametrize("avg_dns", [-1.0, 300.0])
    def test_without_benchmark_the_tip_names_no_public_resolver(self, avg_dns):
        from modules.network_benchmark import _score_dns
        tip = _score_dns(avg_dns).tip
        assert "DNS Benchmark" in tip
        assert not any(ip in tip for ip in _PUBLIC_RESOLVERS)


# ── Blocked test addresses (R5 item 4, R2 deviation d) ───────────────────────

def _summary_with_a_blocked_host():
    """8.8.8.8 never answers while 1.1.1.1 and the HTTP check do: blocked, not down."""
    from modules.network_log_writer import LogEntry, _compute_summary
    entries = []
    for _ in range(4):
        entries += [
            LogEntry(timestamp="2026-12-13T10:00:00", host="8.8.8.8", rtt_ms=-1.0,
                     status="FAIL", dns_ms=15.0, http_status=204, tcp_ok=1),
            LogEntry(timestamp="2026-12-13T10:00:00", host="1.1.1.1", rtt_ms=12.0,
                     status="OK"),
        ]
    return _compute_summary(entries, "test.csv")


def _uptime_dim(result):
    return next(d for d in result.dimensions if d.name == "Connection Uptime")


def test_uptime_leaves_out_a_host_this_network_blocks():
    result = grade(log_summary=_summary_with_a_blocked_host(), reachability_hint=True)
    assert _uptime_dim(result).value_label == "100.0 %"


def test_uptime_counts_every_host_with_the_hint_off():
    result = grade(log_summary=_summary_with_a_blocked_host(), reachability_hint=False)
    assert _uptime_dim(result).value_label == "50.0 %"
