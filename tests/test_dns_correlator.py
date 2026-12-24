"""Tests for modules/dns_correlator.py — DNS failure / micro-outage correlator."""
import re
from types import SimpleNamespace as NS

import pytest

from modules import dns_correlator, internet_state
from modules.dns_correlator import (
    PingPoint, DnsPoint, CorrelatorResult, _find_outages, PING_TARGETS, DNS_DOMAINS,
)


def test_import():
    from modules import dns_correlator as m
    assert hasattr(m, "scan")
    assert hasattr(m, "PingPoint")
    assert hasattr(m, "CorrelatorResult")


def test_ping_targets_is_list():
    assert isinstance(PING_TARGETS, list)
    assert len(PING_TARGETS) >= 2


def test_dns_domains_is_list():
    assert isinstance(DNS_DOMAINS, list)
    assert len(DNS_DOMAINS) >= 3


def test_ping_point_fields():
    pt = PingPoint(timestamp=1000.0, target="1.1.1.1", rtt_ms=12.5)
    assert pt.target == "1.1.1.1"
    assert pt.rtt_ms == 12.5
    assert pt.is_timeout is False


def test_ping_point_timeout():
    pt = PingPoint(timestamp=1000.0, target="1.1.1.1", rtt_ms=0.0, is_timeout=True)
    assert pt.is_timeout is True


def test_dns_point_fields():
    pt = DnsPoint(timestamp=2000.0, domain="google.com", rtt_ms=5.0, resolved=True)
    assert pt.domain == "google.com"
    assert pt.resolved is True


def test_correlator_result_defaults():
    r = CorrelatorResult()
    assert r.ping_series == []
    assert r.dns_series == []
    assert r.micro_outages == []
    assert r.plain_verdict == ""


def test_find_outages_empty():
    outages, stp_candidates = _find_outages([])
    assert outages == []
    assert stp_candidates == []


def test_find_outages_no_outage():
    series = [PingPoint(timestamp=float(i), target="1.1.1.1", rtt_ms=5.0) for i in range(10)]
    outages, _ = _find_outages(series)
    assert outages == []


def test_find_outages_detects_gap():
    series = []
    for i in range(5):
        series.append(PingPoint(timestamp=float(i), target="1.1.1.1", rtt_ms=5.0))
    for i in range(5, 10):
        series.append(PingPoint(timestamp=float(i), target="1.1.1.1", rtt_ms=0.0, is_timeout=True))
    for i in range(10, 12):
        series.append(PingPoint(timestamp=float(i), target="1.1.1.1", rtt_ms=5.0))
    outages, _ = _find_outages(series)
    assert len(outages) >= 1


# ── The connection test every scan runs ───────────────────────────────────────

ROUTER = "192.168.1.1"


@pytest.fixture
def run(monkeypatch):
    """scan() on a clock of its own: ``silent(target, second)`` says who does not answer.
    A lost ping costs 2 seconds, as on a real network. Returns (result, seconds it took)."""
    clock = [1000.0]
    fake = NS(time=lambda: clock[0], perf_counter=lambda: clock[0],
              sleep=lambda s: clock.__setitem__(0, clock[0] + s))
    monkeypatch.setattr(dns_correlator, "time", fake)
    # The DNS thread has no clock of its own here; its answers are set by each test.
    monkeypatch.setattr(dns_correlator, "_dns_rounds", lambda *_a, **_k: None, raising=False)

    def go(silent=lambda _t, _s: False, internet_works=False):
        said = []
        monkeypatch.setattr(internet_state, "check_internet",
                            lambda: internet_state.InternetCheck(works=internet_works))

        class _Ping:
            """threading.Thread, but at once and on the test's clock."""
            lost = False

            def __init__(self, target=None, args=(), daemon=None):
                self.fn, self.args = target, args

            def start(self):
                self.fn(*self.args)

            def join(self, timeout=None):
                pass

        def ping(target, timeout_sec=2):
            if silent(target, clock[0] - 1000.0):
                _Ping.lost = True
                return None
            return 12.0

        def rest(seconds):
            clock[0] += max(seconds, 2.0 if _Ping.lost else 0.0)
            _Ping.lost = False

        fake.sleep = rest
        monkeypatch.setattr(dns_correlator, "_ping_once", ping)
        monkeypatch.setattr(dns_correlator.threading, "Thread", _Ping)
        result = dns_correlator.scan(gateway_ip=ROUTER, progress_cb=said.append)
        return result, clock[0] - 1000.0, said
    return go


def test_without_internet_it_still_takes_a_minute_and_says_so(run):
    """It counted rounds, not seconds: 60 rounds of 2-second time-outs took two minutes, the
    countdown stood still, and the scan said "this network is large"."""
    result, took, said = run(lambda target, _s: target != ROUTER)
    assert took <= 62
    assert said[0].startswith("Ping/DNS correlation: 60s") and " 60s" not in said[-1]
    assert result.no_internet
    assert result.plain_verdict == ("No internet connection during this test: no test address "
                                    "answered, but your router did.")


def test_a_quiet_minute_reads_as_good_news(run):
    result, took, _said = run()
    assert took <= 62 and not result.no_internet and result.micro_outages == []
    assert result.plain_verdict == "No outages: every test address answered for the whole minute."


def test_an_address_this_network_blocks_is_no_outage(run):
    result, _took, _said = run(lambda target, _s: target == "8.8.8.8")
    assert result.micro_outages == [] and not result.no_internet
    assert result.plain_verdict == (
        "No outages. 8.8.8.8 never answered a ping, although the internet works: this network "
        "probably blocks that.")


def test_a_network_that_blocks_pings_is_not_offline(run):
    result, _took, _said = run(lambda target, _s: target != ROUTER, internet_works=True)
    assert result.micro_outages == [] and not result.no_internet
    assert result.plain_verdict.startswith("No outages. 1.1.1.1 and 8.8.8.8 never answered")


def test_an_internet_hiccup_is_not_a_wrongly_connected_switch(run):
    """Twenty seconds without internet, while the router answers, read "STP RECONVERGENCE
    SIGNATURE DETECTED … a rogue Root Bridge disrupting your network"."""
    result, _took, _said = run(lambda target, s: target != ROUTER and 10 <= s < 30)
    assert result.stp_signatures == [] and result.micro_outages
    assert "STP" not in result.plain_verdict and "switch" not in result.plain_verdict
    assert re.fullmatch(r"1 outage of 2\d seconds: 1\.1\.1\.1 and 8\.8\.8\.8 did not answer\. "
                        r"Your router did, so the problem was beyond it\.", result.plain_verdict)


def test_the_router_going_silent_and_coming_back_can_be_one(run):
    result, _took, _said = run(lambda _t, s: 10 <= s < 32)
    assert [s["target"] for s in result.stp_signatures] == [ROUTER]
    assert "Your router stopped answering for " in result.plain_verdict


def test_a_router_that_is_still_silent_is_no_such_signature(run):
    """The pattern is an outage and a full recovery; Wi-Fi switched off has no recovery."""
    result, _took, _said = run(lambda _t, s: s >= 35)
    assert result.stp_signatures == []


def test_names_that_cannot_be_looked_up_are_said_in_plain_words(run, monkeypatch):
    def failing(domains, result, *_a, **_k):
        result.dns_series.extend(DnsPoint(1.0, d, None, resolved=False) for d in domains)
    monkeypatch.setattr(dns_correlator, "_dns_rounds", failing)
    result, _took, _said = run()
    assert result.dns_only_failures
    assert "Names could not be looked up (DNS)" in result.plain_verdict
