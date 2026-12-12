"""D2 — a network where some default probe targets are blocked (Probe Targets audit 2026-12-11).

The scenario PR #57 was written for: 8.8.8.8, google.com and www.google.com do not
answer (ping and TCP time out; names still resolve, to an address that never answers),
while 1.1.1.1, the other TCP targets, DNS and the HTTP connectivity check all work. The
internet is fine; only some test addresses are unreachable from here.

Played through the real code paths the app runs, with only the probe primitives, clock
and database location faked:

    AvailabilityMonitor.run_cycle() → AlertEngine.evaluate_cycle()   (app.py _on_cycle)
    NetworkLogger cycles → get_summary()                              (Network Logger)
    layer_watch.run_watch() with the real _probe_round                (connection watch)
    root_cause_correlator.correlate(log_summary, layer_watch)         (What's Wrong?)
    isp_vs_router_test.run_isp_vs_router_test()                       (ISP vs Router)

Expected since B2 (modules/probe_reachability.py): no High/Critical finding, no "went
offline" alert for a host that never answered, and one app-health condition pointing
the user to Settings → Monitoring → Probe Targets. Before B2 (v2.6.2–v2.6.3) the logger
alone produced a Critical "Network uptime only 33%" finding (F7).

Scenario 2 (regional plan §5.4): every default target is blocked, while system DNS and
the HTTP connectivity check answer. The same result is expected.
"""
from __future__ import annotations

import socket
import time
from types import SimpleNamespace

import pytest

import modules.availability_monitor as am
from modules import isp_vs_router_test as ivr
from modules import layer_watch as watch
from modules import layer_watch_probes
from modules import network_logger as logger
from modules import probe_settings
from modules.alert_engine import AlertEngine
from modules.alert_suppressor import default_enabled, network_equipment_ids
from modules.app_health import AppHealth
from modules.device_baseline import DeviceBaselines
from modules.evidence import DEFAULT_MIN_CONSECUTIVE
from modules.metric_store import MetricStore
from modules.probe_reachability import ProbeReachabilityWatch, internet_evidence
from modules.root_cause_correlator import CRITICAL, HIGH, correlate

pytestmark = pytest.mark.integration

GW_IP, GW_MAC = "192.168.1.1", "aa:bb:cc:00:00:01"
SYSTEM_DNS = "192.168.1.1"
BLOCKED_NAMES = {"google.com", "www.google.com"}
BLOCKED_IPS = {"8.8.8.8", "142.250.74.36"}   # the second is what www.google.com resolves to
# Scenario 2: every default ping, TCP and direct-DNS target (and the TCP hosts' addresses).
ALL_DEFAULTS_BLOCKED = (BLOCKED_NAMES | BLOCKED_IPS | set(probe_settings.DEFAULTS.ping_hosts)
                        | set(probe_settings.DEFAULTS.tcp_hosts)
                        | set(probe_settings.DEFAULTS.dns_servers)
                        | {"203.0.113.10", "203.0.113.20"})
_RESOLVED = {"www.google.com": "142.250.74.36", "google.com": "142.250.74.36",
             "www.speedtest.net": "203.0.113.10", "www.cloudflare.com": "203.0.113.20"}
UP_RTT = 12.0
CYCLES = 6


_BLOCKED = set(BLOCKED_NAMES | BLOCKED_IPS)   # replaced per scenario by _install()


def _blocked(host: str) -> bool:
    return host in _BLOCKED


def _ping(host, *_a, **_k) -> float:
    return -1.0 if _blocked(host) else UP_RTT


def _tcp(host, *_a, **_k):
    return (False, -1.0, "timed out") if _blocked(host) else (True, 20.0, "")


def _getaddrinfo(host, port, *_a, **_k):
    ip = _RESOLVED.get(host, host)
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]


def _install(monkeypatch, tmp_path, blocked):
    globals()["_BLOCKED"] = set(blocked)
    # Default Probe Targets profile: no saved file.
    monkeypatch.setattr(probe_settings, "_path", lambda: tmp_path / "probe-settings.json")
    net_info = {"gateway": GW_IP, "gateway_mac": GW_MAC, "dns_servers": [SYSTEM_DNS]}
    monkeypatch.setattr("modules.utils_net.get_network_info", lambda *a, **k: dict(net_info))

    # Availability monitor + network logger ping helpers.
    monkeypatch.setattr(am, "_ping", _ping)
    monkeypatch.setattr(am, "_ping_jitter", lambda host, *a, **k: (_ping(host), 1.0))
    monkeypatch.setattr(logger, "_ping_once", _ping)
    monkeypatch.setattr(logger, "_ping_jitter", lambda host, *a, **k: (_ping(host), 1.0))
    monkeypatch.setattr(logger, "_dns_latency_system", lambda *_a, **_k: 15.0)
    monkeypatch.setattr(logger, "_http_check_204", lambda *_a, **_k: (204, 30.0))
    tcp_ok = not set(probe_settings.DEFAULTS.tcp_hosts) <= set(blocked)
    monkeypatch.setattr(logger, "_tcp_check",
                        lambda *_a, **_k: (True, 20.0, 0) if tcp_ok else (False, -1.0, 3))
    # Connection watch: real _probe_round, fake primitives, no connection-setup sampler.
    monkeypatch.setattr(watch, "icmp_ping", _ping)
    monkeypatch.setattr(watch, "tcp_probe", _tcp)
    monkeypatch.setattr(watch.socket, "getaddrinfo", _getaddrinfo)
    monkeypatch.setattr(watch, "find_modem_host", lambda *_a, **_k: None)
    monkeypatch.setattr(watch, "_dns_answers", lambda _name, server, *_a, **_k: not _blocked(server))
    monkeypatch.setattr(watch, "_system_dns_ok", lambda *_a, **_k: True)
    monkeypatch.setattr(watch, "_web_check", lambda *_a, **_k: True)
    monkeypatch.setattr(layer_watch_probes, "_web_check", lambda *_a, **_k: True)
    monkeypatch.setattr(watch, "_setup_sampler", lambda _ctx: None)
    # ISP vs Router.
    monkeypatch.setattr(ivr, "icmp_ping", _ping)
    monkeypatch.setattr(ivr, "_shared_tcp_probe", _tcp)
    return SimpleNamespace(tmp_path=tmp_path, net_info=net_info, monkeypatch=monkeypatch)


@pytest.fixture
def blocked_network(monkeypatch, tmp_path):
    yield _install(monkeypatch, tmp_path, BLOCKED_NAMES | BLOCKED_IPS)
    globals()["_BLOCKED"] = set(BLOCKED_NAMES | BLOCKED_IPS)


@pytest.fixture
def all_defaults_blocked(monkeypatch, tmp_path):
    """Scenario 2: no default target answers; system DNS and the HTTP check do."""
    yield _install(monkeypatch, tmp_path, ALL_DEFAULTS_BLOCKED)
    globals()["_BLOCKED"] = set(BLOCKED_NAMES | BLOCKED_IPS)


def _availability_alerts(env, health=None) -> list:
    """Internet availability worker → alert engine and probe-reachability watch,
    wired as app.py wires them."""
    store = MetricStore(db_path=env.tmp_path / "scenario.db")
    engine = AlertEngine(store=store)
    rules = engine.get_rules()
    for r in rules:
        r.enabled = default_enabled(r.name)
    engine.set_rules(rules)
    engine.set_alert_scope_checker(store.is_device_alert_in_scope)
    engine.set_device_tier_provider(store.get_device_importance_tier)
    engine.set_availability_edge_trigger(DEFAULT_MIN_CONSECUTIVE)
    engine.set_duplicate_outage_suppression(True)
    engine.set_watch_scope(store.is_device_watched,
                           lambda: network_equipment_ids(env.net_info, None))
    engine.set_class_model(True)
    engine.set_device_namer(store.get_device_display_name)

    hosts = list(probe_settings.load_probe_settings().availability_hosts)
    baselines = DeviceBaselines(store, default_degraded_ms=am.DEFAULT_DEGRADED_THRESHOLD)
    monitor = am.AvailabilityMonitor(   # app.py _internet_availability_worker
        store, targets=[am.TargetConfig(h) for h in hosts],
        threshold_provider=baselines.degraded_threshold, confirm_down=True,
        jitter_hosts=hosts, evidence_fn=internet_evidence,
    )
    reachability = ProbeReachabilityWatch(health) if health is not None else None
    now = [int(time.time()) - 3600]
    env.monkeypatch.setattr(am, "time", SimpleNamespace(time=lambda: now[0]))
    fired = []
    for _ in range(CYCLES):
        now[0] += 60
        result = monitor.run_cycle()
        payload = am.cycle_payload(result)
        fired += engine.evaluate_cycle(payload)
        if reachability is not None:
            reachability.on_cycle(payload)
    return fired


def _logger_summary(env):
    log = logger.NetworkLogger(interval_s=0, log_path=env.tmp_path / "scenario.csv",
                               evidence_fn=internet_evidence)   # as the Logger page wires it
    per_cycle = len(log.targets)
    entries = []

    def on_entry(entry):
        entries.append(entry)
        if len(entries) >= per_cycle * CYCLES:
            log._stop_event.set()

    log.start(on_entry=on_entry)
    try:
        log._thread.join(10)
    finally:
        log.stop()
    assert len(entries) == per_cycle * CYCLES
    return log.get_summary()


def _watch_result():
    t = [0.0]

    def sleep(s):
        t[0] += s

    return watch.run_watch(duration_s=20.0, interval_s=2.0, clock=lambda: t[0], sleep=sleep)


def test_blocked_default_targets_are_not_reported_as_an_internet_outage(blocked_network):
    env = blocked_network
    health = AppHealth()

    fired = _availability_alerts(env, health)
    summary = _logger_summary(env)
    watch_res = _watch_result()
    ivr_res = ivr.run_isp_vs_router_test(gateway_ip=GW_IP)
    result = correlate(log_summary=summary, layer_watch=watch_res, gateway_ip=GW_IP)

    # The scenario really is "internet works": the connection watch sees no drop and
    # ISP vs Router does not blame the router or the ISP link.
    assert watch_res.rounds and not watch_res.episodes
    assert ivr_res.category not in ("local", "isp"), ivr_res.verdict

    serious = [f"{f.severity}: {f.headline}" for f in result.findings
               if f.severity in (HIGH, CRITICAL)]
    assert serious == [], f"false internet outage on What's Wrong?: {serious}"

    went_down = [f"{a.rule_type} {a.host}: {a.message}" for a in fired
                 if a.rule_type == "HOST_DOWN"]
    assert went_down == [], f"'went offline' alert for a host that never answered: {went_down}"

    active = health.active()
    assert [c.key for c in active] == ["probes:target_unreachable"]
    assert active[0].severity == "Warning"
    assert active[0].cta_label == "Settings"


def _serious(result):
    return [f"{f.severity}: {f.headline}" for f in result.findings if f.severity in (HIGH, CRITICAL)]


def test_every_default_target_blocked_is_not_an_internet_outage(all_defaults_blocked):
    """Scenario 2 (regional plan §5.4): only system DNS and the HTTP check answer."""
    env = all_defaults_blocked
    health = AppHealth()

    fired = _availability_alerts(env, health)
    summary = _logger_summary(env)
    watch_res = _watch_result()
    result = correlate(log_summary=summary, layer_watch=watch_res, gateway_ip=GW_IP)

    assert _serious(result) == [], f"false internet outage: {_serious(result)}"
    went_down = [f"{a.rule_type} {a.host}" for a in fired if a.rule_type == "HOST_DOWN"]
    assert went_down == []
    active = health.active()
    assert [c.key for c in active] == ["probes:target_unreachable"]
    assert "8.8.8.8" in active[0].what and "1.1.1.1" in active[0].what


def test_flag_off_keeps_the_old_findings(blocked_network):
    """RULE-EXP1: with experimental/probe_reachability_hint off, v2.6.3 behaviour."""
    summary = _logger_summary(blocked_network)
    result = correlate(log_summary=summary, gateway_ip=GW_IP, reachability_hint=False)
    assert _serious(result) == ["CRITICAL: Network uptime only 33.3% — frequent drops detected"]
