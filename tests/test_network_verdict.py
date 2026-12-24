"""The one verdict every screen shows, and which alerts may change it.

First-run plan A6/A7: the header said "All clear" beside a red Dashboard tile and an
alert counter, and "Network healthy" before anything had been checked.
"""
import time

import pytest

from modules.alert_types import needs_attention
from modules.health_score import network_verdict

NOW = 1_800_000_000


def _row(rule_type="HOST_DOWN", severity="WARNING", age_s=60, **extra):
    return {"ts": NOW - age_s, "rule_type": rule_type, "severity": severity,
            "acked_ts": None, "resolved_ts": None, "is_resolution": 0, **extra}


# ── needs_attention ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("rule_type", [
    "HOST_DOWN", "INFRA_UNREACHABLE", "SERVICE_DOWN", "MESH_DEGRADED",
    "ARP_SPOOF", "ROGUE_DHCP", "NEW_EXPOSURE", "NEW_CVE", "CERT_EXPIRED",
])
def test_an_open_problem_needs_attention(rule_type):
    assert needs_attention(_row(rule_type), now=NOW)


@pytest.mark.parametrize("row", [
    _row(acked_ts=NOW),                             # the user has dealt with it
    _row(resolved_ts=NOW),                          # it is over
    _row(is_resolution=1, severity="HEALTHY"),      # the "back to normal" message
    _row("NEW_DEVICE"),                             # news, not a fault
    _row("TREND_FORECAST", severity="CRITICAL"),    # Insight never interrupts (RULE-ALERT3)
    _row("DNS_LATENCY"),                            # stays in Alert History
])
def test_news_and_finished_problems_do_not(row):
    assert not needs_attention(row, now=NOW)


def test_an_outage_not_repeated_for_over_a_day_is_history():
    """A condition that is still true is re-announced daily, so an older row is stale."""
    assert not needs_attention(_row("HOST_DOWN", "CRITICAL", age_s=3 * 86400), now=NOW)


def test_a_security_finding_stays_open_until_the_user_deals_with_it():
    assert needs_attention(_row("NEW_EXPOSURE", age_s=30 * 86400), now=NOW)


def test_rows_from_the_real_store_are_judged(tmp_path):
    from modules.metric_store import MetricStore
    store = MetricStore(db_path=tmp_path / "v.db")
    try:
        now = int(time.time())
        store.record_alert_fired("New Device", "new-devices", "WARNING", "19 new", ts=now,
                                 rule_type="NEW_DEVICE")
        store.record_alert_fired("Host Down", "10.0.0.1", "CRITICAL", "down", ts=now,
                                 rule_type="HOST_DOWN")
        store.record_alert_fired("Host Down", "10.0.0.2", "CRITICAL", "down", ts=now,
                                 rule_type="HOST_DOWN")
        store.record_alert_fired("Host Down", "10.0.0.2", "HEALTHY", "back", ts=now + 1,
                                 rule_type="HOST_DOWN", is_resolution=True)
        open_hosts = [a["host"] for a in store.get_unacked_alerts(older_than_s=-5)
                      if needs_attention(a)]
        assert open_hosts == ["10.0.0.1"]
    finally:
        store.close()


# ── network_verdict ───────────────────────────────────────────────────────────

def test_nothing_checked_yet_is_not_healthy():
    v = network_verdict("CLEAN", [], checked=False)
    assert (v.level, v.state) == ("UNKNOWN", "unknown")
    assert "healthy" not in (v.detail + v.sub_text).lower()


def test_clean_scan_and_no_problems_is_all_clear():
    v = network_verdict("CLEAN", [], checked=True)
    assert (v.level, v.state) == ("CLEAN", "green")


def test_the_worst_input_wins():
    assert network_verdict("HIGH", [], checked=True).level == "HIGH"
    assert network_verdict("CLEAN", [_row()], checked=True).level == "MEDIUM"
    assert network_verdict("MEDIUM", [_row(severity="CRITICAL")], checked=True).level == "HIGH"


def test_a_problem_counts_even_before_the_first_scan():
    assert network_verdict("CLEAN", [_row()], checked=False).level == "MEDIUM"


def test_detail_says_how_many_problems_are_open():
    assert "2 problems" in network_verdict("CLEAN", [_row(), _row()], checked=True).detail
    assert "1 problem " in network_verdict("CLEAN", [_row()], checked=True).detail + " "


# ── Without internet ──────────────────────────────────────────────────────────

OFFLINE = ("no internet connection", "Your router answers, but nothing beyond it does.")


@pytest.mark.parametrize("checked", [True, False])
def test_no_internet_is_never_all_clear(checked):
    """A first start without internet said "All clear" beside "Offline" in the status bar."""
    v = network_verdict("CLEAN", [], checked=checked, offline=OFFLINE)
    assert (v.level, v.state, v.offline) == ("MEDIUM", "amber", True)
    assert (v.detail, v.sub_text) == OFFLINE


def test_the_outage_is_named_even_when_its_alert_is_open():
    """ "1 problem needs your attention" said less than the app knew."""
    v = network_verdict("CLEAN", [_row("INTERNET_DOWN", "CRITICAL")], checked=True, offline=OFFLINE)
    assert (v.level, v.detail, v.open_problems) == ("HIGH", OFFLINE[0], 1)


def test_other_problems_are_counted_beside_the_outage():
    v = network_verdict("CLEAN", [_row("INTERNET_DOWN", "CRITICAL"), _row(), _row()],
                        checked=True, offline=OFFLINE)
    assert v.detail == "no internet connection, and 2 other problems need your attention"
    one = network_verdict("HIGH", [_row()], checked=True, offline=OFFLINE)
    assert (one.level, one.detail) == (
        "HIGH", "no internet connection, and 1 other problem needs your attention")


def test_with_internet_nothing_changes():
    assert network_verdict("CLEAN", [], checked=True) == network_verdict(
        "CLEAN", [], checked=True, offline=None)
    assert network_verdict("CLEAN", [], checked=True).offline is False
