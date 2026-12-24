"""Tests for modules/layer_watch.py — the connection watch behind
What's Wrong? → "My connection keeps dropping".

The centrepiece is a replay of a real troubleshooting session (2026-12-02):
ping, DNS and the modem stayed healthy the whole time while new TCP
connections to the internet failed intermittently. A ping-only check calls
that line healthy; the connection watch must call it "connections cut beyond
the router".
"""
from __future__ import annotations

import threading
import time
from datetime import datetime

import pytest

from modules import layer_watch as lw
from modules import layer_watch_findings as lwf
from modules.layer_watch import ProbeRound
from modules.root_cause_types import HIGH, MEDIUM


# ── Helpers ───────────────────────────────────────────────────────────────────

def _ok_round(ts: float, **overrides) -> ProbeRound:
    """A round where every probe passed (modem known)."""
    fields = dict(
        ts=ts,
        gateway_ping=True,
        modem_tcp=True,
        public_ping=True,
        dns_system=True,
        dns_direct=True,
        tcp_internet=True,
        web_check=True,
    )
    fields.update(overrides)
    return ProbeRound(**fields)


def _ts(hh: int, mm: int, ss: int) -> float:
    return datetime(2026, 12, 2, hh, mm, ss).timestamp()


# Times at which "DNS ok  TCP False" was logged in the real session.
_SESSION_FAILURES = ["07:12:43", "07:13:48", "07:14:54", "07:16:01", "07:16:33", "07:17:05"]


def _session_rounds() -> list[ProbeRound]:
    """07:12:00 → 07:17:30 every 2 s, plus one failing round at each logged failure time."""
    fail_ts = {_ts(7, int(t[3:5]), int(t[6:8])) for t in _SESSION_FAILURES}
    grid = {_ts(7, 12, 0) + 2 * i for i in range(166)}
    return [_ok_round(t, tcp_internet=t not in fail_ts) for t in sorted(grid | fail_ts)]


# ── Import ────────────────────────────────────────────────────────────────────

def test_import():
    assert callable(lw.run_watch)
    assert callable(lw.classify_round)


# ── Decision ladder: the first "no" names the broken layer ───────────────────

def test_healthy_round():
    assert lw.classify_round(_ok_round(0)) == lw.LAYER_HEALTHY


def test_gateway_fail_is_local_link():
    r = _ok_round(0, gateway_ping=False, modem_tcp=False, public_ping=False,
                  dns_system=False, tcp_internet=False, web_check=False)
    assert lw.classify_round(r) == lw.LAYER_LOCAL_LINK


def test_modem_fail_is_router():
    r = _ok_round(0, modem_tcp=False, public_ping=False, tcp_internet=False)
    assert lw.classify_round(r) == lw.LAYER_ROUTER


def test_public_ping_fail_is_upstream():
    r = _ok_round(0, public_ping=False, dns_system=False, tcp_internet=False)
    assert lw.classify_round(r) == lw.LAYER_UPSTREAM


def test_dns_fail_is_dns():
    r = _ok_round(0, dns_system=False, tcp_internet=True)
    assert lw.classify_round(r) == lw.LAYER_DNS


def test_dns_direct_only_failure_is_not_a_dns_problem():
    """Apps use the system resolver; a failing direct query alone is not the fault."""
    r = _ok_round(0, dns_direct=False)
    assert lw.classify_round(r) == lw.LAYER_HEALTHY


def test_dns_falls_back_to_direct_when_system_untested():
    r = _ok_round(0, dns_system=None, dns_direct=False)
    assert lw.classify_round(r) == lw.LAYER_DNS


def test_tcp_fail_with_everything_else_ok_is_beyond_router():
    r = _ok_round(0, tcp_internet=False)
    assert lw.classify_round(r) == lw.LAYER_TCP


def test_os_check_fail_only():
    r = _ok_round(0, web_check=False)
    assert lw.classify_round(r) == lw.LAYER_OS_CHECK


def test_untested_modem_rung_is_skipped():
    """Without a known modem, a router fault surfaces as upstream — never as 'router'."""
    r = _ok_round(0, modem_tcp=None, public_ping=False, tcp_internet=False)
    assert lw.classify_round(r) == lw.LAYER_UPSTREAM


def test_untestable_probe_is_skipped():
    r = _ok_round(0, public_ping=False)
    assert lw.classify_round(r, untestable=frozenset({"public_ping"})) == lw.LAYER_HEALTHY


# ── Episode grouping ──────────────────────────────────────────────────────────

def test_consecutive_failures_merge_into_one_episode():
    rounds = [
        _ok_round(0),
        _ok_round(2, tcp_internet=False),
        _ok_round(4, tcp_internet=False),
        _ok_round(6),
        _ok_round(8, dns_system=False),
    ]
    episodes, untestable = lw.analyse(rounds)
    assert untestable == frozenset()
    assert [(e.layer, e.start_ts, e.end_ts, e.rounds) for e in episodes] == [
        (lw.LAYER_TCP, 2, 4, 2),
        (lw.LAYER_DNS, 8, 8, 1),
    ]


def test_layer_change_starts_new_episode():
    rounds = [_ok_round(0, tcp_internet=False), _ok_round(2, public_ping=False, tcp_internet=False)]
    episodes, _ = lw.analyse(rounds)
    assert [e.layer for e in episodes] == [lw.LAYER_TCP, lw.LAYER_UPSTREAM]


def test_icmp_probe_that_never_succeeds_is_untestable():
    """Some routers and networks drop ping entirely — that is not an outage."""
    rounds = [_ok_round(t, gateway_ping=False, public_ping=False) for t in range(0, 20, 2)]
    episodes, untestable = lw.analyse(rounds)
    assert untestable == frozenset({"gateway_ping", "public_ping"})
    assert episodes == []


def test_icmp_probe_that_sometimes_succeeds_stays_testable():
    rounds = [_ok_round(0), _ok_round(2, public_ping=False, tcp_internet=False)]
    episodes, untestable = lw.analyse(rounds)
    assert untestable == frozenset()
    assert [e.layer for e in episodes] == [lw.LAYER_UPSTREAM]


# ── Replay of the 2026-12-02 session ──────────────────────────────────────────

def test_session_replay_episodes():
    result = lw.build_result(_session_rounds(), duration_s=330, modem_host="192.168.254.1")
    assert len(result.episodes) == 6
    assert {e.layer for e in result.episodes} == {lw.LAYER_TCP}
    starts = [datetime.fromtimestamp(e.start_ts).strftime("%H:%M:%S") for e in result.episodes]
    assert starts == _SESSION_FAILURES


def test_session_replay_finding():
    result = lw.build_result(_session_rounds(), duration_s=330, modem_host="192.168.254.1")
    findings = lwf.watch_findings(result)
    assert len(findings) == 1
    f = findings[0]
    assert f.category == lw.CAT_TCP
    assert f.severity == HIGH
    assert "beyond your router" in f.headline
    for t in _SESSION_FAILURES:
        assert t in f.detail
    assert f.remediation
    assert f.verify_step


def test_no_failures_no_findings():
    result = lw.build_result([_ok_round(t) for t in range(0, 20, 2)], duration_s=20)
    assert lwf.watch_findings(result) == []
    assert result.failed_rounds == 0


def test_each_layer_produces_its_own_finding_category():
    cases = {
        lw.CAT_LOCAL_LINK: dict(gateway_ping=False, public_ping=False, tcp_internet=False),
        lw.CAT_ROUTER:     dict(modem_tcp=False, public_ping=False, tcp_internet=False),
        lw.CAT_UPSTREAM:   dict(public_ping=False, tcp_internet=False),
        lw.CAT_DNS:        dict(dns_system=False),
        lw.CAT_TCP:        dict(tcp_internet=False),
        lw.CAT_OS_CHECK:   dict(web_check=False),
    }
    for category, failing in cases.items():
        rounds = [_ok_round(0), _ok_round(2, **failing), _ok_round(4)]
        findings = lwf.watch_findings(lw.build_result(rounds, duration_s=6))
        assert [f.category for f in findings] == [category], category
    setup_cats = {lw.CAT_SETUP_DNS, lw.CAT_SETUP_SYN, lw.CAT_SETUP_TLS, lw.CAT_SETUP_REFUSED,
                  lw.CAT_SETUP_SERVER}
    assert set(cases) | {lw.CAT_TCP_SLOW, lw.CAT_LOAD} | setup_cats == set(lw.WATCH_CATEGORIES)


def test_unknown_modem_mentions_router_or_modem():
    rounds = [_ok_round(0, modem_tcp=None), _ok_round(2, modem_tcp=None, public_ping=False, tcp_internet=False)]
    findings = lwf.watch_findings(lw.build_result(rounds, duration_s=4))
    assert findings[0].category == lw.CAT_UPSTREAM
    assert "router" in findings[0].detail.lower()


def test_timeline_lists_every_episode():
    result = lw.build_result(_session_rounds(), duration_s=330, modem_host="192.168.254.1")
    text = lwf.format_timeline(result)
    for t in _SESSION_FAILURES:
        assert t in text


# ── run_watch scheduling (injected probes, fake clock) ───────────────────────

class _FakeClock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, s):
        self.now += max(s, 0.0)


def test_run_watch_round_count_and_progress():
    clock = _FakeClock()
    calls = []
    progress = []

    def round_fn():
        calls.append(clock.now)
        return _ok_round(clock.now, tcp_internet=len(calls) not in (3, 4, 7))

    result = lw.run_watch(
        duration_s=20, interval_s=2,
        progress_cb=lambda elapsed, total, drops: progress.append((elapsed, total, drops)),
        round_fn=round_fn, clock=clock.monotonic, sleep=clock.sleep,
    )
    assert len(calls) == 10
    assert len(result.rounds) == 10
    assert len(result.episodes) == 2
    assert progress[-1][2] == 2
    assert all(p[1] == 20 for p in progress)


def test_run_watch_stops_early():
    clock = _FakeClock()
    stop = threading.Event()
    n = []

    def round_fn():
        n.append(1)
        if len(n) == 3:
            stop.set()
        return _ok_round(clock.now)

    result = lw.run_watch(duration_s=120, interval_s=2, stop_event=stop,
                          round_fn=round_fn, clock=clock.monotonic, sleep=clock.sleep)
    assert len(result.rounds) == 3
    assert result.stopped_early


def test_run_watch_real_stop_event_returns_quickly():
    """With the real clock, a set stop_event must end the watch within one interval."""
    stop = threading.Event()
    t0 = time.monotonic()
    timer = threading.Timer(0.2, stop.set)
    timer.start()
    lw.run_watch(duration_s=60, interval_s=2, stop_event=stop, round_fn=lambda: _ok_round(time.time()))
    timer.cancel()
    assert time.monotonic() - t0 < 2.5


# ── Modem discovery ───────────────────────────────────────────────────────────

def test_find_modem_prefers_configured_host():
    seen = []

    def tcp(host, port, timeout=0.8):
        seen.append((host, port))
        return (host == "10.9.9.9" and port == 80), 1.0, ""

    assert lw.find_modem_host("192.168.68.1", configured="10.9.9.9", tcp_fn=tcp) == ("10.9.9.9", 80)


def test_find_modem_probes_well_known_addresses():
    def tcp(host, port, timeout=0.8):
        return (host == "192.168.254.1" and port == 80), 1.0, ""

    assert lw.find_modem_host("192.168.68.1", tcp_fn=tcp) == ("192.168.254.1", 80)


def test_find_modem_skips_gateway_and_its_subnet():
    def tcp(host, port, timeout=0.8):
        return True, 1.0, ""  # everything answers

    found = lw.find_modem_host("192.168.1.1", tcp_fn=tcp)
    assert found is not None
    assert not found[0].startswith("192.168.1.")


def test_find_modem_none_when_nothing_answers():
    assert lw.find_modem_host("192.168.68.1", tcp_fn=lambda h, p, timeout=0.8: (False, -1.0, "x")) is None


# ── Correlator integration ────────────────────────────────────────────────────

def test_correlate_includes_watch_findings():
    from modules.root_cause_correlator import correlate
    result = lw.build_result(_session_rounds(), duration_s=330, modem_host="192.168.254.1")
    corr = correlate(layer_watch=result)
    assert any(f.category == lw.CAT_TCP for f in corr.findings)


def test_correlate_healthy_watch_says_so():
    from modules.root_cause_correlator import correlate
    result = lw.build_result([_ok_round(t) for t in range(0, 120, 2)], duration_s=120)
    corr = correlate(layer_watch=result)
    assert corr.findings == []
    assert "no drops" in corr.plain_summary.lower()


# ── Scaling guard (tests.instructions.md) ─────────────────────────────────────

def _best_time(fn, repeats=25):
    """The fastest run, in CPU time where the clock is fine enough (not on Windows):
    other work on the machine must not count."""
    clock = time.process_time if time.get_clock_info("process_time").resolution < 1e-5 else time.perf_counter
    times = [0.0] * repeats
    for i in range(repeats):
        t0 = clock()
        fn()
        times[i] = clock() - t0
    return min(times)


def test_analyse_scaling():
    def build(n):
        return [_ok_round(i * 2, tcp_internet=(i % 7 != 0)) for i in range(n)]
    small, large = build(300), build(3000)
    t_small = _best_time(lambda: lw.analyse(small))
    t_large = _best_time(lambda: lw.analyse(large))
    if t_small < 1e-7:
        pytest.skip("below measurement threshold")
    ratio = t_large / t_small
    assert ratio < 30, (          # linear is 10x, O(n²) 100x; noise reached 15x
        f"Scaling ratio {ratio:.1f}x for 10x input suggests O(n²) regression "
        f"(t_small={t_small:.6f}s, t_large={t_large:.6f}s)"
    )


# ── Evidence export: the timeline reaches the shareable outputs ──────────────

def test_correlate_carries_watch_timeline():
    from modules.root_cause_correlator import correlate
    result = lw.build_result(_session_rounds(), duration_s=330, modem_host="192.168.254.1")
    corr = correlate(layer_watch=result)
    for t in _SESSION_FAILURES:
        assert t in corr.watch_timeline


def test_correlate_without_watch_has_empty_timeline():
    from modules.root_cause_correlator import correlate
    assert correlate().watch_timeline == ""


def test_forum_markdown_includes_watch_timeline():
    from modules.forum_export import build_diagnosis_markdown
    from modules.root_cause_correlator import correlate
    result = lw.build_result(_session_rounds(), duration_s=330, modem_host="192.168.254.1")
    md = build_diagnosis_markdown(correlate(layer_watch=result), symptom="dropping")
    assert "### Connection watch" in md
    for t in _SESSION_FAILURES:
        assert t in md


# ── Slow connects: first SYN lost, retry got through (live finding 2026-12-02) ─

def _round_with_connect_ms(ts, ms_values):
    r = _ok_round(ts)
    r.tcp_ms = {f"site{i}": ms for i, ms in enumerate(ms_values)}
    return r


def test_connect_stats_counts_retries_and_failures():
    rounds = [
        _round_with_connect_ms(0, [30, 1015, 40]),
        _round_with_connect_ms(2, [1031, -1.0, 20]),
    ]
    res = lw.build_result(rounds, duration_s=4)
    assert res.connect_stats() == (6, 2, 1)   # attempts, needed a retry, failed


def test_frequent_retries_without_drops_give_slow_start_finding():
    rounds = [_round_with_connect_ms(i * 2, [1020 if i % 3 == 0 else 30, 25, 40]) for i in range(30)]
    findings = lwf.watch_findings(lw.build_result(rounds, duration_s=60))
    assert [f.category for f in findings] == [lw.CAT_TCP_SLOW]
    assert findings[0].severity == MEDIUM
    assert "%" in findings[0].detail


def test_rare_retries_are_not_reported():
    rounds = [_round_with_connect_ms(i * 2, [1020 if i == 0 else 30, 25, 40]) for i in range(30)]
    assert lwf.watch_findings(lw.build_result(rounds, duration_s=60)) == []


def test_drop_finding_mentions_retry_rate_and_suppresses_slow_finding():
    rounds = [_round_with_connect_ms(i * 2, [1020 if i % 3 == 0 else 30, 25, 40]) for i in range(30)]
    rounds[10].tcp_internet = False
    findings = lwf.watch_findings(lw.build_result(rounds, duration_s=60))
    assert [f.category for f in findings] == [lw.CAT_TCP]
    assert "retry" in findings[0].detail


def test_timeline_reports_lost_syn_rate():
    rounds = [_round_with_connect_ms(i * 2, [1020, 25, 40]) for i in range(5)]
    assert "lost-SYN rate 33%" in lwf.format_timeline(lw.build_result(rounds, duration_s=10))


# ── Lost-SYN rate as a headline metric (check 11, 2026-12-02 08:17) ──────────

def test_lost_syn_pct_counts_retries_and_failures():
    """A connect that needed a retry lost ≥1 SYN; one not done within 3 s lost ≥2."""
    rounds = [_round_with_connect_ms(0, [30, 1015, 40]), _round_with_connect_ms(2, [1031, -1.0, 20])]
    assert lw.build_result(rounds, duration_s=4).lost_syn_pct() == 50.0


def test_lost_syn_pct_none_without_tcp_probes():
    assert lw.build_result([_ok_round(0)], duration_s=2).lost_syn_pct() is None


def test_correlate_reports_lost_syn_metric():
    from modules.root_cause_correlator import correlate
    rounds = [_round_with_connect_ms(i * 2, [1020 if i % 2 else 30, 25, 40]) for i in range(10)]
    corr = correlate(layer_watch=lw.build_result(rounds, duration_s=20))
    assert corr.metrics["lost_syn_pct"] == pytest.approx(100 * 5 / 30, abs=0.1)


def test_forum_markdown_shows_lost_syn_next_to_download():
    from modules.forum_export import build_diagnosis_markdown
    from modules.root_cause_types import CorrelationResult
    md = build_diagnosis_markdown(CorrelationResult(metrics={"download_mbps": 610.0, "lost_syn_pct": 13.3}))
    assert "| Download speed | 610.0 Mbps |" in md
    assert "| Connections losing first packet (lost SYN) | 13.3% |" in md


def test_slow_start_finding_counts_failed_connects_as_lost_syns():
    # 2 of 30 rounds have one failed connect (minority — no drop episode), plus 2 retries
    rounds = [_round_with_connect_ms(i * 2, [-1.0 if i in (3, 9) else (1020 if i in (5, 15) else 30), 25, 40])
              for i in range(30)]
    for r in rounds:
        r.tcp_internet = True
    findings = lwf.watch_findings(lw.build_result(rounds, duration_s=60))
    assert findings == []   # 4 of 90 = 4% — below the 10% threshold
    rounds = [_round_with_connect_ms(i * 2, [-1.0 if i % 4 == 0 else 30, 1020 if i % 4 == 1 else 25, 40])
              for i in range(30)]
    for r in rounds:
        r.tcp_internet = True
    findings = lwf.watch_findings(lw.build_result(rounds, duration_s=60))
    assert [f.category for f in findings] == [lw.CAT_TCP_SLOW]
    assert "lost their first packet" in findings[0].detail


def test_probe_pool_fits_one_full_round():
    """Every probe of a round must start at once — a queued probe times out as a false drop."""
    assert lw._POOL_WORKERS >= 4 + 1 + 1 + len(lw.TCP_TARGETS)


# ── DNS vs "everything but ping is cut" (live finding 2026-12-02 08:15) ──────

def test_both_resolvers_and_tcp_failing_is_beyond_router_not_dns():
    """Both external resolvers silent AND TCP failing while ping works: the path drops all but ICMP."""
    r = _ok_round(0, dns_system=False, dns_direct=False, tcp_internet=False)
    assert lw.classify_round(r) == lw.LAYER_TCP


def test_both_resolvers_failing_with_tcp_ok_is_dns():
    r = _ok_round(0, dns_system=False, dns_direct=False, tcp_internet=True)
    assert lw.classify_round(r) == lw.LAYER_DNS


def test_system_resolver_failing_with_direct_ok_is_dns_even_if_tcp_fails():
    r = _ok_round(0, dns_system=False, dns_direct=True, tcp_internet=False)
    assert lw.classify_round(r) == lw.LAYER_DNS


def test_tcp_finding_says_lookups_failed_too_when_they_did():
    rounds = [_ok_round(0), _ok_round(2, dns_system=False, dns_direct=False, tcp_internet=False), _ok_round(4)]
    f = lwf.watch_findings(lw.build_result(rounds, duration_s=6))[0]
    assert f.category == lw.CAT_TCP
    assert "name lookups kept working" not in f.detail
    assert "lookups failed" in f.detail


def test_dns_advice_names_the_resolver_that_worked():
    rounds = [_ok_round(0), _ok_round(2, dns_system=False, dns_direct=True), _ok_round(4)]
    res = lw.build_result(rounds, duration_s=6, dns_server="1.1.1.1", direct_dns_server="8.8.8.8")
    f = lwf.watch_findings(res)[0]
    assert f.category == lw.CAT_DNS
    import re
    assert re.findall(r"\d{1,3}(?:\.\d{1,3}){3}", f.remediation) == ["8.8.8.8"]


# ── Phase 1b: live per-round updates for the on-screen ladder ────────────────

def test_run_watch_reports_each_round_live():
    clock = _FakeClock()
    n = []
    updates = []

    def round_fn():
        n.append(1)
        return _ok_round(clock.now, tcp_internet=len(n) != 3)

    lw.run_watch(duration_s=10, interval_s=2, round_fn=round_fn,
                 clock=clock.monotonic, sleep=clock.sleep, round_cb=updates.append)
    assert len(updates) == 5
    assert [u.layer for u in updates] == [lw.LAYER_HEALTHY, lw.LAYER_HEALTHY, lw.LAYER_TCP,
                                         lw.LAYER_HEALTHY, lw.LAYER_HEALTHY]
    assert updates[1].drops == 0 and updates[1].last_drop is None
    assert updates[2].drops == 1 and updates[2].last_drop.layer == lw.LAYER_TCP
    assert updates[-1].drops == 1
    assert updates[-1].total_s == 10
    assert updates[-1].untestable == frozenset()
    assert updates[-1].lost_syn_pct is None      # these rounds carry no TCP timings
    assert updates[0].round.ts == 0


def test_live_update_reports_untestable_probes():
    clock = _FakeClock()
    updates = []
    lw.run_watch(duration_s=6, interval_s=2,
                 round_fn=lambda: _ok_round(clock.now, gateway_ping=False),
                 clock=clock.monotonic, sleep=clock.sleep, round_cb=updates.append)
    assert updates[-1].untestable == frozenset({"gateway_ping"})
    assert updates[-1].layer == lw.LAYER_HEALTHY


def test_probe_round_records_probe_times(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    monkeypatch.setattr(lw, "icmp_ping", lambda host, timeout=2.0: 4.0 if host == "10.0.0.1" else -1.0)
    monkeypatch.setattr(lw, "tcp_probe",
                        lambda h, p, timeout=3.0: (True, 1020.0, "") if h == "10.9.0.1" else (True, 20.0, ""))
    monkeypatch.setattr(lw, "_dns_answers", lambda name, server, timeout=2.5: True)
    monkeypatch.setattr(lw, "_web_check", lambda url: True)
    ctx = lw._Context(gateway_ip="10.0.0.1", modem_host="10.8.0.1", modem_port=80,
                      dns_server="10.7.0.1", direct_dns_server="10.7.0.2",
                      tcp_targets={"a": "10.9.0.1", "b": "10.9.0.2", "c": "10.9.0.3"})
    with ThreadPoolExecutor(lw._POOL_WORKERS) as pool:
        r = lw._probe_round(ctx, pool)
    assert r.gateway_ping is True and r.ms["gateway_ping"] == 4.0
    assert r.public_ping is False and r.ms["public_ping"] == -1.0
    assert r.modem_tcp is True and r.ms["modem_tcp"] == 20.0
    assert r.dns_system is True and r.ms["dns_system"] >= 0
    assert r.tcp_ms == {"a": 1020.0, "b": 20.0, "c": 20.0}
    assert r.tcp_internet is True


# ── Connection setup timing sampled within the watch (item 2) ────────────────

class _SyncExecutor:
    """Runs submitted work immediately — makes setup sampling deterministic."""

    def submit(self, fn, *args):
        from concurrent.futures import Future
        fut: Future = Future()
        fut.set_result(fn(*args))
        return fut

    def shutdown(self, wait=True, cancel_futures=False):
        return None


def _timing(ts, tcp_ms=30.0):
    from modules.connection_timing import SetupTiming
    return SetupTiming(ts=ts, host="www.example.com", namelookup_ms=10.0,
                       connect_ms=10.0 + tcp_ms, appconnect_ms=10.0 + tcp_ms + 60.0,
                       starttransfer_ms=10.0 + tcp_ms + 110.0)


def test_run_watch_samples_connection_setup_every_n_rounds():
    clock = _FakeClock()
    updates = []
    result = lw.run_watch(
        duration_s=20, interval_s=2, round_fn=lambda: _ok_round(clock.now),
        clock=clock.monotonic, sleep=clock.sleep, round_cb=updates.append,
        setup_fn=lambda: _timing(clock.now), setup_every=5, setup_executor=_SyncExecutor(),
    )
    assert len(result.rounds) == 10
    assert len(result.setup_timings) == 2
    with_setup = [u for u in updates if u.setup is not None]
    assert len(with_setup) == 2
    assert with_setup[0].setup is result.setup_timings[0]


def test_run_watch_without_setup_fn_takes_no_setup_samples():
    clock = _FakeClock()
    result = lw.run_watch(duration_s=10, interval_s=2, round_fn=lambda: _ok_round(clock.now),
                          clock=clock.monotonic, sleep=clock.sleep)
    assert result.setup_timings == []


def test_every_kept_setup_sample_was_reported_live():
    """The results card counts samples from the live updates; the timeline uses
    result.setup_timings. A sample still in flight when the watch ends is
    dropped rather than kept unreported, so both always agree."""
    clock = _FakeClock()
    updates = []
    result = lw.run_watch(
        duration_s=12, interval_s=2, round_fn=lambda: _ok_round(clock.now),
        clock=clock.monotonic, sleep=clock.sleep, round_cb=updates.append,
        setup_fn=lambda: _timing(clock.now), setup_every=5, setup_executor=_SyncExecutor(),
    )
    live = [u.setup for u in updates if u.setup is not None]
    assert len(result.rounds) == 6
    assert result.setup_timings == live
    assert len(live) == 1          # the round-5 sample finished after the last round


def test_setup_categories_are_watch_categories():
    for cat in (lw.CAT_SETUP_DNS, lw.CAT_SETUP_SYN, lw.CAT_SETUP_TLS, lw.CAT_SETUP_SERVER):
        assert cat in lw.WATCH_CATEGORIES


# ── Probe targets blocked on this network (regional plan §5.4, scenario 2) ──

def _all_targets_blocked_rounds(n=10):
    """Ping to 1.1.1.1 and TCP to every target never work; the HTTP check always does."""
    return [_ok_round(float(i), public_ping=False, tcp_internet=False, dns_direct=False)
            for i in range(n)]


def test_targets_that_never_answer_while_the_http_check_works_are_not_testable():
    episodes, untestable = lw.analyse(_all_targets_blocked_rounds())
    assert episodes == []
    assert {"public_ping", "tcp_internet"} <= untestable


def test_flag_off_reports_the_blocked_targets_as_drops():
    episodes, untestable = lw.analyse(_all_targets_blocked_rounds(), reachability_hint=False)
    assert [e.layer for e in episodes] == [lw.LAYER_UPSTREAM]
    assert "tcp_internet" not in untestable


def test_a_real_outage_still_counts_when_the_http_check_fails_too():
    rounds = [_ok_round(float(i), public_ping=False, tcp_internet=False, dns_direct=False,
                        web_check=False) for i in range(10)]
    episodes, untestable = lw.analyse(rounds)
    assert [e.layer for e in episodes] == [lw.LAYER_UPSTREAM]
    assert "tcp_internet" not in untestable


def test_intermittent_tcp_drops_stay_real_with_the_hint_on():
    rounds = [_ok_round(float(i), tcp_internet=(i % 3 != 0)) for i in range(9)]
    episodes, _ = lw.analyse(rounds)
    assert episodes and all(e.layer == lw.LAYER_TCP for e in episodes)
