"""
MODEM_SIGNAL_DROP signal quality — measured on the reference network 2026-07 → 12:
146 firings, of which only 21 were genuinely unusual (< mean - 2σ).

Three defects, each pinned here:
  1. The SINR threshold reused BaselineMetric.low_threshold(), which clamps at 0
     (sensible for Mbps, wrong for dB). Mean 0.1 dB / σ 1.1 dB → honest threshold
     ≈ -2 dB, clamped to 0 → 46% of normal readings counted as "well below usual".
  2. 5G detection was `"5G" in network_type`. The ZTE reports "ENDC" (5G NSA) and
     "NR5G": ENDC → LTE was missed, NR5G → ENDC was reported as a downgrade.
  3. One bad 30 s poll fired, and a band downgrade only existed for the single poll
     where the type changed, so it "resolved" on the very next poll.
"""
from __future__ import annotations

import pytest

from modules.alert_baseline import modem_sinr_dropped
from modules.alert_engine import AlertEngine, AlertRule
from modules.alert_engine_checks import is_5g_network_type

# Shape of the real modem: mean ≈ 0.1 dB, σ ≈ 1.1 dB, often negative.
REAL_PRIOR = [-1.5, -1.0, -0.5, 0.0, 0.5, 1.0, 1.5, 0.2, -0.2, 0.0] * 3


def _engine(min_consecutive=None):
    kw = {} if min_consecutive is None else {"min_consecutive": min_consecutive}
    return AlertEngine(rules=[
        AlertRule(name="modem", rule_type="MODEM_SIGNAL_DROP", min_samples=20,
                  cooldown_s=0, **kw),
    ])


def _firings(alerts):
    return [a for a in alerts if not a.is_resolution]


# ── 1. negative dB must not be clamped to 0 ───────────────────────────────────

def test_normal_negative_sinr_is_not_a_drop():
    assert modem_sinr_dropped(-0.5, REAL_PRIOR, min_samples=20) is False


def test_genuinely_low_negative_sinr_is_a_drop():
    assert modem_sinr_dropped(-4.0, REAL_PRIOR, min_samples=20) is True


# ── 2. 5G family detection ────────────────────────────────────────────────────

@pytest.mark.parametrize("nt", ["ENDC", "NR5G", "NR5G_SA", "5G NR NSA", "5G-NSA", "nr5g"])
def test_5g_types_recognised(nt):
    assert is_5g_network_type(nt) is True


@pytest.mark.parametrize("nt", ["LTE", "WCDMA", "", None])
def test_non_5g_types(nt):
    assert is_5g_network_type(nt) is False


def test_nr5g_to_endc_is_not_a_downgrade():
    eng = _engine(min_consecutive=1)
    fired = eng.evaluate_modem_checks("ENDC", 5.0, [5.0, 6.0] * 15, "NR5G")
    assert _firings(fired) == []


def test_endc_to_lte_is_a_downgrade():
    eng = _engine(min_consecutive=1)
    fired = eng.evaluate_modem_checks("LTE", 8.0, [8.0, 9.0] * 15, "ENDC")
    assert len(_firings(fired)) == 1
    assert "5G" in fired[0].message


# ── 3. sustained, and the downgrade is a condition with an end ────────────────

def test_default_requires_three_consecutive_bad_polls():
    eng = _engine()
    out = []
    out += eng.evaluate_modem_checks("LTE", -4.0, REAL_PRIOR, "LTE")
    out += eng.evaluate_modem_checks("LTE", 0.0, REAL_PRIOR, "LTE")    # recovers
    out += eng.evaluate_modem_checks("LTE", -4.0, REAL_PRIOR, "LTE")
    out += eng.evaluate_modem_checks("LTE", -4.0, REAL_PRIOR, "LTE")
    assert _firings(out) == [], "two bad polls in a row are not yet sustained"
    out += eng.evaluate_modem_checks("LTE", -4.0, REAL_PRIOR, "LTE")
    assert len(_firings(out)) == 1


def test_downgrade_stays_open_until_back_on_5g():
    eng = _engine(min_consecutive=1)
    prior = [8.0, 9.0] * 15
    out = eng.evaluate_modem_checks("ENDC", 8.5, prior, "ENDC")
    # Dashboard passes the previous poll's type, so from poll 2 on prior is LTE too
    out += eng.evaluate_modem_checks("LTE", 8.5, prior, "ENDC")
    for _ in range(5):
        out += eng.evaluate_modem_checks("LTE", 8.5, prior, "LTE")
    assert len(_firings(out)) == 1
    assert [a for a in out if a.is_resolution] == [], "still on LTE — not resolved"
    out += eng.evaluate_modem_checks("ENDC", 8.5, prior, "LTE")
    assert len([a for a in out if a.is_resolution]) == 1
