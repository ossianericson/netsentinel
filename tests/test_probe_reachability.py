"""Tests for modules/probe_reachability.py — noticing blocked test addresses (audit B2, §5.4).

A target is "blocked here" when it failed at >= 3 check times, each time with evidence
that the internet worked (another target answered, system DNS resolved, the gateway
answered or the HTTP check passed), and it answered at none of the check times.
"""
from __future__ import annotations

from modules import probe_reachability as pr
from modules.network_log_writer import LogEntry
from modules.probe_reachability import CheckMoment, blocked_targets, moments_from_log


def _m(answered, evidence=(), ts=0.0):
    return CheckMoment(ts=ts, answered=dict(answered), evidence=frozenset(evidence))


def test_a_target_that_failed_three_times_while_another_answered_is_blocked():
    moments = [_m({"8.8.8.8": False, "1.1.1.1": True}, ts=t) for t in range(3)]
    blocked = blocked_targets(moments)
    assert [b.host for b in blocked] == ["8.8.8.8"]
    assert blocked[0].failed_checks == 3
    assert blocked[0].evidence == frozenset({pr.EVIDENCE_OTHER_TARGET})


def test_two_failed_check_times_are_not_enough():
    moments = [_m({"8.8.8.8": False, "1.1.1.1": True}, ts=t) for t in range(2)]
    assert blocked_targets(moments) == ()


def test_a_failure_without_evidence_does_not_count():
    """Everything failing at once is an outage, not a blocked address."""
    moments = [_m({"8.8.8.8": False, "1.1.1.1": True}, ts=0),
               _m({"8.8.8.8": False, "1.1.1.1": False}, ts=1),
               _m({"8.8.8.8": False, "1.1.1.1": True}, ts=2)]
    assert blocked_targets(moments) == ()
    moments.append(_m({"8.8.8.8": False, "1.1.1.1": True}, ts=3))
    assert [b.failed_checks for b in blocked_targets(moments)] == [3]


def test_a_target_that_answered_once_is_flaky_not_blocked():
    moments = [_m({"8.8.8.8": False, "1.1.1.1": True}, ts=t) for t in range(5)]
    moments.append(_m({"8.8.8.8": True, "1.1.1.1": True}, ts=5))
    assert blocked_targets(moments) == ()


def test_the_http_check_is_evidence_when_every_target_fails():
    moments = [_m({"8.8.8.8": False, "1.1.1.1": False},
                  evidence={pr.EVIDENCE_HTTP, pr.EVIDENCE_SYSTEM_DNS}, ts=t) for t in range(3)]
    blocked = blocked_targets(moments)
    assert [b.host for b in blocked] == ["8.8.8.8", "1.1.1.1"]
    assert all(b.evidence == frozenset({pr.EVIDENCE_HTTP, pr.EVIDENCE_SYSTEM_DNS})
               for b in blocked)


def test_system_dns_alone_is_not_evidence():
    """The OS and the router answer the test name from cache during an outage, so a
    cached answer must not turn a real outage into "blocked here" (RULE-SURF1)."""
    moments = [_m({"8.8.8.8": False, "1.1.1.1": False}, evidence={pr.EVIDENCE_SYSTEM_DNS},
                  ts=t) for t in range(5)]
    assert blocked_targets(moments) == ()


def test_min_failures_is_configurable():
    moments = [_m({"8.8.8.8": False, "1.1.1.1": True})]
    assert [b.host for b in blocked_targets(moments, min_failures=1)] == ["8.8.8.8"]


# ── Network Logger entries → check moments ──────────────────────────────────

def _entry(host, ok, *, dns_ms=-1.0, http_status=-1, tcp_ok=-1, ts="2026-12-11T10:00:00"):
    return LogEntry(timestamp=ts, host=host, rtt_ms=12.0 if ok else -1.0,
                    status="OK" if ok else "FAIL", dns_ms=dns_ms, http_status=http_status,
                    tcp_ok=tcp_ok)


def _logger_cycle(ok_by_host, **first_host_fields):
    """One logger cycle: DNS/HTTP/TCP results ride on the first host's entry only."""
    hosts = list(ok_by_host)
    return ([_entry(hosts[0], ok_by_host[hosts[0]], **first_host_fields)]
            + [_entry(h, ok_by_host[h]) for h in hosts[1:]])


def test_logger_entries_group_into_one_moment_per_cycle():
    entries = []
    for _ in range(3):
        entries += _logger_cycle({"8.8.8.8": False, "1.1.1.1": True, "google.com": False},
                                 dns_ms=15.0, http_status=204, tcp_ok=1)
    moments = moments_from_log(entries)
    assert len(moments) == 3
    assert moments[0].answered == {"8.8.8.8": False, "1.1.1.1": True, "google.com": False}
    assert moments[0].evidence == frozenset({pr.EVIDENCE_SYSTEM_DNS, pr.EVIDENCE_HTTP,
                                             pr.EVIDENCE_OTHER_TARGET})
    assert [b.host for b in blocked_targets(moments)] == ["8.8.8.8", "google.com"]


def test_logger_failed_http_and_dns_are_not_evidence():
    entries = []
    for _ in range(3):
        entries += _logger_cycle({"8.8.8.8": False, "1.1.1.1": False},
                                 dns_ms=-1.0, http_status=0, tcp_ok=0)
    assert all(m.evidence == frozenset() for m in moments_from_log(entries))
    assert blocked_targets(moments_from_log(entries)) == ()


def test_empty_log_has_no_moments():
    assert moments_from_log([]) == []


# ── Root Cause Correlator: Network Logger uptime finding (§5.4 a) ───────────

from modules.network_log_writer import _compute_summary  # noqa: E402
from modules.root_cause_correlator import CRITICAL, HIGH, INFO, correlate  # noqa: E402


def _blocked_logger_summary(cycles=6, also_drop=()):
    entries = []
    for i in range(cycles):
        ok = {"8.8.8.8": False, "1.1.1.1": True, "google.com": False}
        for host in also_drop:
            ok[host] = i % 2 == 0
        entries += _logger_cycle(ok, dns_ms=15.0, http_status=204)
    return _compute_summary(entries, "")


def test_blocked_logger_targets_do_not_read_as_lost_uptime():
    result = correlate(log_summary=_blocked_logger_summary())
    serious = [f.headline for f in result.findings if f.severity in (HIGH, CRITICAL)]
    assert serious == []
    info = [f for f in result.findings if f.category == pr.CAT_BLOCKED_TARGET]
    assert len(info) == 1 and info[0].severity == INFO
    assert info[0].headline == ("8.8.8.8 and google.com never answered from this network — "
                                "probably blocked here, not an outage")
    assert "Probe Targets" in info[0].remediation


def test_flag_off_keeps_the_old_uptime_finding():
    result = correlate(log_summary=_blocked_logger_summary(), reachability_hint=False)
    assert [f.headline for f in result.findings if f.severity == CRITICAL] == [
        "Network uptime only 33.3% — frequent drops detected"]
    assert not [f for f in result.findings if f.category == pr.CAT_BLOCKED_TARGET]


def test_a_real_drop_on_another_target_still_counts():
    """1.1.1.1 answers only every other cycle: real loss, measured without the blocked hosts."""
    result = correlate(log_summary=_blocked_logger_summary(also_drop=("1.1.1.1",)))
    uptime = [f for f in result.findings if f.category == "Chronic Connectivity Loss"]
    assert len(uptime) == 1 and uptime[0].headline.startswith("Network uptime only 50.0%")


# ── Traceroute "likely your ISP" finding (§5.4 b) ───────────────────────────

from modules import network_diagnostics as nd  # noqa: E402
from modules.probe_settings import DEFAULTS  # noqa: E402


def _trace_diag(*, target_ok=False, others_ok=True, http_ok=True, target="8.8.8.8"):
    hops = [nd.TraceHop(1, "192.168.1.1", 2.0)] + [nd.TraceHop(i, "*", -1.0) for i in range(2, 8)]
    pings = [nd.PingResult("Gateway", "192.168.1.1", 2.0, "OK"),
             nd.PingResult(target, target, 20.0 if target_ok else -1.0,
                           "OK" if target_ok else "FAIL"),
             nd.PingResult("1.1.1.1", "1.1.1.1", 15.0 if others_ok else -1.0,
                           "OK" if others_ok else "FAIL")]
    http = [nd.HttpResult("Google 204", 204 if http_ok else 0, 30.0, "OK" if http_ok else "FAIL")]
    return nd.DiagnosticsResult(ping_results=pings, http_results=http, trace_hops=hops,
                                trace_target=target, gateway_ip="192.168.1.1")


def _isp_findings(result):
    return [f for f in result.findings if f.category == "External ISP Issue"]


def test_unanswered_trace_target_is_inconclusive_not_an_isp_fault():
    result = correlate(diag_result=_trace_diag())
    assert _isp_findings(result) == []
    route = [f for f in result.findings if f.category == pr.CAT_TRACE_INCONCLUSIVE]
    assert len(route) == 1 and route[0].severity == INFO
    assert "8.8.8.8 did not answer in this test" in route[0].headline
    assert "blocked" not in route[0].headline.lower()
    assert "Probe Targets" in route[0].remediation


def test_flag_off_does_not_blame_the_isp_for_a_working_connection():
    """With the hint off the route note is gone, but the internet still answered."""
    result = correlate(diag_result=_trace_diag(), reachability_hint=False)
    assert result.findings == []


def test_a_real_outage_still_blames_the_isp():
    """Nothing beyond the router answered: no evidence the internet works."""
    result = correlate(diag_result=_trace_diag(others_ok=False, http_ok=False))
    assert [f.severity for f in _isp_findings(result)] == [HIGH]
    assert not [f for f in result.findings if f.category == pr.CAT_TRACE_INCONCLUSIVE]


def test_silent_hops_before_a_target_that_answers_are_no_fault():
    """The target, another host and HTTP all answered: routers on the way ignore traceroute."""
    result = correlate(diag_result=_trace_diag(target_ok=True))
    assert result.findings == []


def test_diagnostics_record_where_the_trace_went(monkeypatch):
    monkeypatch.setattr(nd, "_ping_host", lambda host, stop_event=None: (10.0, host))
    monkeypatch.setattr(nd, "run_dns_benchmark", lambda stop_event=None: [])
    monkeypatch.setattr(nd, "_http_check", lambda url: (204, 10.0))
    monkeypatch.setattr(nd, "_get_public_ip", lambda: "")
    monkeypatch.setattr(nd, "_speed_test", lambda: -1.0)
    monkeypatch.setattr(nd, "_traceroute", lambda target, max_hops=15: [])
    monkeypatch.setattr(nd, "_dns_leak_test", lambda: None)
    monkeypatch.setattr(nd, "load_probe_settings", lambda: DEFAULTS)
    assert nd.scan(gateway_ip="192.168.1.1").trace_target == DEFAULTS.ping_hosts[0]


# ── Background monitoring → app-health condition (B2) ───────────────────────

import modules.availability_monitor as am  # noqa: E402
from modules.app_health import AppHealth  # noqa: E402
from modules.app_health_catalogue import PROBE_TARGET_UNREACHABLE  # noqa: E402
from modules.probe_reachability import ProbeReachabilityWatch, internet_evidence  # noqa: E402


class _Store:
    def record_availability_cycle(self, *_a):
        pass  # the monitor's writes are not under test here

    def record_device_event(self, **_k):
        pass  # the monitor's writes are not under test here


def _monitor(monkeypatch, up, evidence_fn=None):
    monkeypatch.setattr(am, "_ping", lambda host, *a, **k: 10.0 if host in up else -1.0)
    return am.AvailabilityMonitor(_Store(), targets=[am.TargetConfig("8.8.8.8"),
                                                     am.TargetConfig("1.1.1.1")],
                                  evidence_fn=evidence_fn)


def test_evidence_is_gathered_only_when_every_internet_target_failed(monkeypatch):
    asked = []

    def evidence():
        asked.append(1)
        return frozenset({pr.EVIDENCE_HTTP})

    assert _monitor(monkeypatch, up={"1.1.1.1"}, evidence_fn=evidence).run_cycle().evidence \
        == frozenset()
    assert asked == []
    result = _monitor(monkeypatch, up=set(), evidence_fn=evidence).run_cycle()
    assert result.evidence == frozenset({pr.EVIDENCE_HTTP}) and asked == [1]
    assert am.cycle_payload(result)["evidence"] == [pr.EVIDENCE_HTTP]


def test_a_failing_evidence_check_is_no_evidence(monkeypatch):
    def boom():
        raise OSError("no route")

    assert _monitor(monkeypatch, up=set(), evidence_fn=boom).run_cycle().evidence == frozenset()


def test_cycle_payload_keeps_the_signal_shape():
    r = am.CycleResult(ts=5, states={"8.8.8.8": "DOWN"}, rtts={"8.8.8.8": -1.0})
    assert am.cycle_payload(r) == {"ts": 5, "states": {"8.8.8.8": "DOWN"},
                                   "rtts": {"8.8.8.8": -1.0}, "evidence": [], "off_network": False,
                                   "rechecked": [], "internet": False, "router": "", "router_answers": None}


def test_internet_evidence_runs_the_http_check_and_system_dns(monkeypatch):
    from modules import layer_watch_probes
    monkeypatch.setattr(layer_watch_probes, "_web_check", lambda url: True)
    monkeypatch.setattr(pr.socket, "getaddrinfo", lambda *a, **k: [("ok",)])
    assert internet_evidence() == frozenset({pr.EVIDENCE_HTTP, pr.EVIDENCE_SYSTEM_DNS})
    monkeypatch.setattr(layer_watch_probes, "_web_check", lambda url: False)
    assert internet_evidence() == frozenset({pr.EVIDENCE_SYSTEM_DNS})


def _cycle(rtts, evidence=()):
    return {"ts": 0, "states": {}, "rtts": dict(rtts), "evidence": sorted(evidence)}


def test_watch_raises_the_condition_after_three_cycles_and_clears_it_on_an_answer():
    health = AppHealth()
    watch = ProbeReachabilityWatch(health)
    blocked = {"8.8.8.8": -1.0, "1.1.1.1": 12.0}
    for _ in range(2):
        watch.on_cycle(_cycle(blocked))
    assert health.active() == []
    watch.on_cycle(_cycle(blocked))
    [cond] = health.active()
    assert cond.key == PROBE_TARGET_UNREACHABLE.key == "probes:target_unreachable"
    assert cond.severity == "Warning" and cond.cta_label == "Settings"
    assert cond.cta_focus == "Probe Targets"
    assert "8.8.8.8" in cond.what
    watch.on_cycle(_cycle({"8.8.8.8": 30.0, "1.1.1.1": 12.0}))
    assert health.active() == []


def test_watch_reset_forgets_old_targets():
    health = AppHealth()
    watch = ProbeReachabilityWatch(health)
    for _ in range(3):
        watch.on_cycle(_cycle({"8.8.8.8": -1.0, "1.1.1.1": 12.0}))
    assert health.active()
    watch.reset()
    assert health.active() == []
    watch.on_cycle(_cycle({"9.9.9.9": -1.0, "1.1.1.1": 12.0}))
    assert health.active() == []


def test_watch_keeps_a_bounded_window():
    watch = ProbeReachabilityWatch(AppHealth(), max_moments=4)
    for _ in range(10):
        watch.on_cycle(_cycle({"8.8.8.8": -1.0, "1.1.1.1": 12.0}))
    assert len(watch._moments) == 4


# ── Network Logger: evidence when every target failed (scenario 2) ──────────

from modules import network_logger as nl  # noqa: E402


def _run_logger(monkeypatch, tmp_path, up, evidence_fn, cycles=3):
    monkeypatch.setattr(nl, "_ping_once", lambda host, *a, **k: 10.0 if host in up else -1.0)
    monkeypatch.setattr(nl, "_dns_latency_system", lambda *_a, **_k: 15.0)
    log = nl.NetworkLogger(interval_s=0, targets=["8.8.8.8", "1.1.1.1"],
                           log_path=tmp_path / "l.csv", evidence_fn=evidence_fn)
    entries = []

    def on_entry(e):
        entries.append(e)
        if len(entries) >= 2 * cycles:
            log._stop_event.set()

    log.start(on_entry=on_entry)
    log._thread.join(10)
    log.stop()
    return log.get_summary()


def test_logger_records_evidence_only_when_every_target_failed(monkeypatch, tmp_path):
    asked = []

    def evidence():
        asked.append(1)
        return frozenset({pr.EVIDENCE_HTTP})

    # The cycle in which the test stops the logger gathers no evidence, so run 4.
    summary = _run_logger(monkeypatch, tmp_path, up=set(), evidence_fn=evidence, cycles=4)
    assert len(asked) >= 3
    assert [b.host for b in blocked_targets(moments_from_log(summary.entries))] == [
        "8.8.8.8", "1.1.1.1"]

    asked.clear()
    _run_logger(monkeypatch, tmp_path, up={"1.1.1.1"}, evidence_fn=evidence)
    assert asked == []


def test_logger_without_evidence_fn_records_none(monkeypatch, tmp_path):
    summary = _run_logger(monkeypatch, tmp_path, up=set(), evidence_fn=None)
    assert blocked_targets(moments_from_log(summary.entries)) == ()


# ── Uptime without blocked test addresses (R5 item 4, R2 deviation d) ─────────
# Network Grade and the ISP report read uptime_pct straight from the logger summary,
# which counts a host this network blocks as a failed ping every cycle.

def _summary(cycles):
    from modules.network_log_writer import _compute_summary
    entries = []
    for ok_by_host in cycles:
        entries += _logger_cycle(ok_by_host, dns_ms=15.0, http_status=204, tcp_ok=1)
    return _compute_summary(entries, "test.csv")


def test_uptime_leaves_out_a_blocked_host():
    summary = _summary([{"8.8.8.8": False, "1.1.1.1": True}] * 4)
    assert summary.uptime_pct == 50.0          # what Network Grade reads today
    view = pr.uptime_excluding_blocked(summary)
    assert view.uptime_pct == 100.0
    assert view.total_pings == 4
    assert [b.host for b in view.blocked] == ["8.8.8.8"]
    assert all(o.host != "8.8.8.8" for o in view.outages)


def test_uptime_is_unchanged_when_nothing_is_blocked():
    cycles = [{"8.8.8.8": True, "1.1.1.1": True}] * 3 + [{"8.8.8.8": False, "1.1.1.1": False}]
    summary = _summary(cycles)
    view = pr.uptime_excluding_blocked(summary)
    assert view.blocked == ()
    assert view.uptime_pct == summary.uptime_pct
    assert view.total_pings == summary.total_pings
    assert view.outages == list(summary.outages)
