"""
Trend Forecast — correct ETA, confidence-aware severity, a rate with a unit.

Live case (reference DB, 2026-12): Critical "RTT rising at 2.0ms; projected to
reach 100 ms in ~1 min" at R² = 0.01. Mechanism: analyse_host_rtt() regresses
over x in HOURS, but _project_hours_to_threshold() assumes x in SECONDS and
divides by 3600 again — every ETA was 3600× too short (the real projection was
~2.5 days). Fit confidence never touched severity, and "2.0ms" was the current
value, not the rate.
"""
from __future__ import annotations

import time

from modules.alert_engine import AlertEngine, AlertRule
from modules.metric_store_schema import RttPoint
from modules.trend_analyser import TrendReport, TrendResult, analyse_host_rtt


class _Store:
    def __init__(self, points):
        self._points = points

    def query_rtt_history(self, host, hours=24.0):
        return self._points


def _points(values, step_s=300):
    now = time.time()
    n = len(values)
    return [RttPoint(ts=int(now - (n - 1 - i) * step_s), host="h", rtt_ms=v,
                     loss_pct=0.0, jitter_ms=1.0) for i, v in enumerate(values)]


def _rtt(results):
    return next(r for r in results if r.metric == "rtt_ms")


def test_eta_uses_hours_not_seconds():
    # 1 ms/h rise over 2 h, ending at 2 ms → 100 ms in ~98 h.
    vals = [i / 12.0 for i in range(25)]          # 0 → 2.0 ms, 5-min steps
    r = _rtt(analyse_host_rtt(_Store(_points(vals)), "h"))
    assert r.eta_hours is not None
    assert 95 <= r.eta_hours <= 101


def test_summary_names_the_rate_with_a_unit():
    vals = [i / 12.0 for i in range(25)]
    r = _rtt(analyse_host_rtt(_Store(_points(vals)), "h"))
    assert "ms/h" in r.summary
    assert "1.0 ms/h" in r.summary


def test_noisy_fit_is_not_a_warning():
    # Fast rise but R² far below 0.7 → never above Info.
    vals = [2, 40, 1, 45, 3, 50, 2, 60, 1, 70, 2, 80]
    r = _rtt(analyse_host_rtt(_Store(_points(vals)), "h"))
    assert r.r_squared < 0.7
    assert r.severity in ("INFO", "CLEAN")


def _result(severity="CRITICAL", r2=0.95, eta=3.0):
    return TrendResult(host="10.0.0.5", metric="rtt_ms", window_hours=24, sample_count=20,
                       current_value=40.0, mean_value=30.0, slope_per_hour=20.0,
                       r_squared=r2, threshold=100.0, eta_hours=eta, direction="RISING",
                       severity=severity, summary="10.0.0.5 — RTT rising 20.0 ms/h")


def _trend_engine():
    return AlertEngine(store=None, rules=[
        AlertRule(name="Trend Forecast", rule_type="TREND_FORECAST")])


def test_trend_alert_is_at_most_warning():
    fired = _trend_engine().evaluate_trend_checks(TrendReport(ts=0, results=[_result()]))
    assert [a.severity for a in fired] == ["WARNING"]


def test_low_confidence_trend_raises_no_alert():
    fired = _trend_engine().evaluate_trend_checks(
        TrendReport(ts=0, results=[_result(severity="WARNING", r2=0.4)]))
    assert fired == []


def test_rate_unit_for_loss_is_percent_per_hour():
    now = time.time()
    pts = [RttPoint(ts=int(now - (24 - i) * 300), host="h", rtt_ms=5.0,
                    loss_pct=i * 0.05, jitter_ms=1.0) for i in range(25)]
    r = next(x for x in analyse_host_rtt(_Store(pts), "h") if x.metric == "loss_pct")
    assert "%/h" in r.summary
