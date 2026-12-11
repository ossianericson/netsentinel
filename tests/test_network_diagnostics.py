"""Tests for modules/network_diagnostics.py — health check dataclasses and helpers."""
from __future__ import annotations

import pytest


def test_import():
    from modules import network_diagnostics  # noqa: F401


def test_ping_result_dataclass():
    from modules.network_diagnostics import PingResult
    r = PingResult(host="8.8.8.8", ip="8.8.8.8", rtt_ms=12.5, status="ok")
    assert r.host == "8.8.8.8"
    assert r.rtt_ms == pytest.approx(12.5)
    assert r.status == "ok"


def test_dns_result_dataclass():
    from modules.network_diagnostics import DnsResult
    r = DnsResult(server="8.8.8.8", domain="example.com",
                  latency_ms=3.2, resolved_ip="93.184.216.34", status="ok")
    assert r.server == "8.8.8.8"
    assert r.status == "ok"


def test_http_result_dataclass():
    from modules.network_diagnostics import HttpResult
    r = HttpResult(url="https://example.com", status_code=200,
                   latency_ms=45.0, status="ok")
    assert r.status_code == 200
    assert r.status == "ok"


def test_trace_hop_dataclass():
    from modules.network_diagnostics import TraceHop
    hop = TraceHop(hop=1, ip="10.0.0.1", rtt_ms=0.5)
    assert hop.hop == 1
    assert hop.ip == "10.0.0.1"
    assert hop.rtt_ms == pytest.approx(0.5)


def test_dns_leak_entry_dataclass():
    from modules.network_diagnostics import DnsLeakEntry
    entry = DnsLeakEntry(server_ip="1.1.1.1", country="US", org="Cloudflare")
    assert entry.server_ip == "1.1.1.1"
    assert entry.org == "Cloudflare"


def test_dns_leak_result_dataclass():
    from modules.network_diagnostics import DnsLeakResult, DnsLeakEntry
    entry = DnsLeakEntry(server_ip="1.1.1.1", country="US", org="Cloudflare")
    result = DnsLeakResult(resolvers_seen=[entry], leak_detected=False,
                            plain_verdict="No leak detected")
    assert result.leak_detected is False
    assert len(result.resolvers_seen) == 1
    assert "leak" in result.plain_verdict.lower() or isinstance(result.plain_verdict, str)


def test_diagnostics_result_structure():
    from modules.network_diagnostics import DiagnosticsResult, PingResult
    pr = PingResult(host="1.1.1.1", ip="1.1.1.1", rtt_ms=5.0, status="ok")
    result = DiagnosticsResult(
        ping_results=[pr], dns_results=[], http_results=[],
        trace_hops=[], dns_leak=None, download_mbps=None,
        public_ip=None, plain_verdict="ok", gateway_ip="192.168.1.1",
    )
    assert len(result.ping_results) == 1
    assert result.dns_results == []


def test_scan_function_exists():
    from modules.network_diagnostics import scan
    import inspect
    assert callable(scan)
    sig = inspect.signature(scan)
    assert len(sig.parameters) >= 1



# ── 3a: the 2 MB probe is a quick check, not the line's speed ─────────────────

def _offline_scan(monkeypatch, probe_mbps):
    from modules import network_diagnostics as nd
    monkeypatch.setattr(nd, "_ping_host", lambda host, stop_event=None: (12.0, "1.1.1.1"))
    monkeypatch.setattr(nd, "run_dns_benchmark", lambda stop_event=None: [])
    monkeypatch.setattr(nd, "_http_check", lambda url: (200, 30.0))
    monkeypatch.setattr(nd, "_get_public_ip", lambda: "")
    monkeypatch.setattr(nd, "_speed_test", lambda: probe_mbps)
    monkeypatch.setattr(nd, "_traceroute", lambda target="8.8.8.8", max_hops=15: [])
    monkeypatch.setattr(nd, "_dns_leak_test", lambda: None)
    return nd.scan(gateway_ip="192.168.68.1")


def test_verdict_calls_the_probe_a_quick_check_not_the_line_speed(monkeypatch):
    # 61 Mbps from one 2 MB download on a ~490 Mbps line.
    verdict = _offline_scan(monkeypatch, 61.3).plain_verdict
    assert "Quick 2 MB download check" in verdict
    assert "61 Mbps" in verdict
    assert "Speed Test" in verdict
    assert "Download ≈" not in verdict


def test_verdict_without_the_probe_does_not_call_it_a_speed_test(monkeypatch):
    verdict = _offline_scan(monkeypatch, -1.0).plain_verdict
    assert verdict.startswith("✅ Connectivity OK.")
    assert "Quick download check unavailable" in verdict


def test_dns_benchmark_records_each_resolver_address(monkeypatch):
    """A5: the grade's DNS tip names the resolver to set, so each row carries its address."""
    from modules import network_diagnostics as nd
    from modules.probe_settings import DEFAULTS
    monkeypatch.setattr(nd, "load_probe_settings", lambda: DEFAULTS)
    monkeypatch.setattr(nd, "_dns_latency", lambda domain, server: (10.0, "203.0.113.7"))
    rows = {r.server: r.server_ip for r in nd.run_dns_benchmark()}
    assert rows == {"System DNS": "", "Cloudflare": "1.1.1.1", "Google": "8.8.8.8",
                    "Quad9": "9.9.9.9"}
