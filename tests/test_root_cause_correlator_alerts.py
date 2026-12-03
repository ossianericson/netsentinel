"""Tests for modules/root_cause_correlator_alerts.py (RULE-AH1 split of
root_cause_correlator.py — see tests/test_root_cause_correlator.py for the
full behavioral coverage via correlate(recent_alerts=...))."""


def test_import():
    from modules.root_cause_correlator_alerts import correlate_recent_alerts
    assert correlate_recent_alerts


def test_empty_alerts_no_findings():
    from modules.root_cause_correlator_alerts import correlate_recent_alerts
    findings = []
    correlate_recent_alerts([], findings)
    assert findings == []


def test_modem_alert_appends_one_finding():
    from modules.root_cause_correlator_alerts import correlate_recent_alerts
    findings = []
    alerts = [{"rule_name": "Modem Signal Drop", "host": "modem", "message": "dropped", "ts": 1700000000}]
    correlate_recent_alerts(alerts, findings)
    assert len(findings) == 1
    assert findings[0].verify_step


# ── Regression 2026-12-02: a recovery alert surfaced as a HIGH problem ───────
# What's Wrong? showed "HIGH — Radio signal issue: Your modem's signal is back to
# normal." The resolution alert shares the rule name with the drop it closes,
# and the newest-per-rule pick chose the resolution as if it were the problem.

_DROP = {"rule_name": "Modem Signal Drop", "host": "modem", "severity": "WARNING",
         "message": "Modem SINR dropped to 1.5 dB (normal 9 dB).", "ts": 1_700_000_000,
         "is_resolution": 0}
_BACK = {"rule_name": "Modem Signal Drop", "host": "modem", "severity": "HEALTHY",
         "message": "Your modem's signal is back to normal.", "ts": 1_700_000_600,
         "is_resolution": 1}


def test_recovery_alert_is_never_reported_as_the_problem():
    from modules.root_cause_correlator_alerts import correlate_recent_alerts
    findings = []
    correlate_recent_alerts([_DROP, _BACK], findings)
    assert len(findings) == 1
    assert "back to normal" not in findings[0].headline
    assert "SINR dropped" in findings[0].headline


def test_recovered_problem_says_so_and_is_downgraded():
    from modules.root_cause_correlator_alerts import correlate_recent_alerts
    from modules.root_cause_types import MEDIUM
    findings = []
    correlate_recent_alerts([_DROP, _BACK], findings)
    f = findings[0]
    assert "recovered" in f.headline
    assert f.severity == MEDIUM          # HIGH while ongoing; one level lower once recovered


def test_only_a_resolution_alert_gives_no_finding():
    from modules.root_cause_correlator_alerts import correlate_recent_alerts
    findings = []
    correlate_recent_alerts([_BACK], findings)
    assert findings == []


def test_problem_newer_than_its_resolution_is_still_ongoing():
    from modules.root_cause_correlator_alerts import correlate_recent_alerts
    from modules.root_cause_types import HIGH
    findings = []
    again = dict(_DROP, ts=1_700_001_000)
    correlate_recent_alerts([_DROP, _BACK, again], findings)
    assert findings[0].severity == HIGH
    assert "recovered" not in findings[0].headline
