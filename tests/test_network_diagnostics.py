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


# ── DNS leak test ────────────────────────────────────────────────────────────
#
# Shape captured from bash.ws on 2026-12-12: the first entry is the caller's own public
# IP and the last is a sentence, neither is a resolver. Public resolvers answer from many
# addresses, so the count of addresses says nothing about a leak.

def _entry(ip, org, kind="dns"):
    return {"ip": ip, "country": "se", "country_name": "Sweden",
            "asn": f"AS1 {org}", "org": org, "type": kind}


def _leak_reply(*orgs):
    return [
        _entry("203.0.113.7", "My ISP", "ip"),
        *(_entry(f"198.51.100.{i}", org) for i, org in enumerate(orgs)),
        {"ip": "DNS may be leaking.", "country": "", "country_name": "",
         "asn": "", "org": "", "type": "conclusion"},
    ]


def _run_leak_test(monkeypatch, reply, vpn=False):
    import io
    import json
    from modules import network_diagnostics as nd

    def urlopen(_req, timeout=None):
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(json.dumps(reply).encode())

    monkeypatch.setattr(nd.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(nd.socket, "getaddrinfo", lambda *a, **kw: [])
    monkeypatch.setattr(nd, "_vpn_active", lambda: vpn, raising=False)
    return nd._dns_leak_test()


def test_dns_leak_test_lists_resolvers_and_ignores_the_other_entries(monkeypatch):
    """Regression: the reply was parsed with an unimported name, so this test failed on
    every run from 2026-06-20 to v2.7.0."""
    result = _run_leak_test(monkeypatch, _leak_reply(*["Cloudflare Inc"] * 4, *["Google LLC"] * 8))
    assert len(result.resolvers_seen) == 12
    assert result.resolvers_seen[0].org == "Cloudflare Inc"
    assert result.leak_detected is False
    assert "Cloudflare Inc" in result.plain_verdict and "Google LLC" in result.plain_verdict


def test_dns_leak_is_reported_only_for_two_private_operators_on_a_vpn(monkeypatch):
    """A leak means the VPN's resolver and another one (your ISP's) both answer."""
    both = _leak_reply("VPN Provider AB", "My ISP")
    on_vpn = _run_leak_test(monkeypatch, both, vpn=True)
    assert on_vpn.leak_detected is True
    assert "VPN Provider AB" in on_vpn.plain_verdict and "My ISP" in on_vpn.plain_verdict

    no_vpn = _run_leak_test(monkeypatch, both, vpn=False)
    assert no_vpn.leak_detected is False
    assert "No VPN" in no_vpn.plain_verdict

    # Cloudflare beside the VPN's own resolver is a choice, not the ISP listening in.
    chosen = _run_leak_test(monkeypatch, _leak_reply("VPN Provider AB", "Cloudflare Inc"), vpn=True)
    assert chosen.leak_detected is False


def test_one_operator_on_a_vpn_asks_the_user_to_check_it_is_not_the_isp(monkeypatch):
    """The test cannot know who the ISP is: the public IP it sees is the VPN's."""
    result = _run_leak_test(monkeypatch, _leak_reply("My ISP"), vpn=True)
    assert result.leak_detected is False
    assert "My ISP" in result.plain_verdict
    assert "internet provider" in result.plain_verdict


@pytest.mark.parametrize("reply", [
    TimeoutError("timed out"),
    {"error": "No DNS servers found. Try again..."},
], ids=["unreachable", "no resolvers seen"])
def test_a_dns_leak_test_that_could_not_run_is_not_testable(monkeypatch, reply):
    result = _run_leak_test(monkeypatch, reply, vpn=True)
    assert result.not_testable is True
    assert result.leak_detected is False
    assert result.plain_verdict.startswith("Could not test for a DNS leak.")
    assert "timed out" not in result.plain_verdict  # raw exception text (RULE-A2)


# ── HTTPS checks trust roots Windows has not downloaded yet (RULE-NET3) ──────
#
# R2 live check: https://1.1.1.1 read "No answer" although 1.1.1.1 answered ping and DNS.
# Its chain ends at an SSL.com root that Windows fetches only on demand, so Python's
# default context failed with CERTIFICATE_VERIFY_FAILED. A local server signed by a test
# CA stands in for that root: the Windows store never holds it, certifi is pointed at it.

def _make_ca_and_server_cert(tmp_path, name):
    import datetime
    import ipaddress
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"NetSentinel test CA {name}")])
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name)
          .public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
          .not_valid_before(now - datetime.timedelta(days=1))
          .not_valid_after(now + datetime.timedelta(days=1))
          .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
          .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False),
                         critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()),
                         critical=False)
          .sign(ca_key, hashes.SHA256()))
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")]))
            .issuer_name(ca_name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName(
                [x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
                           critical=False)
            .sign(ca_key, hashes.SHA256()))
    pem = serialization.Encoding.PEM
    ca_file = tmp_path / f"{name}_ca.pem"
    ca_file.write_bytes(ca.public_bytes(pem))
    chain_file = tmp_path / f"{name}_server.pem"
    chain_file.write_bytes(cert.public_bytes(pem) + key.private_bytes(
        pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return ca_file, chain_file


@pytest.fixture
def local_https(tmp_path):
    """An HTTPS server on 127.0.0.1 whose CA is in no system store. Yields (url, ca_file)."""
    import http.server
    import ssl
    import threading

    ca_file, chain_file = _make_ca_and_server_cert(tmp_path, "server")

    class _Ok(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *_args):
            pass  # keep the test output quiet

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Ok)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2  # CodeQL py/insecure-protocol (#1680)
    ctx.load_cert_chain(chain_file)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"https://127.0.0.1:{server.server_address[1]}/", ca_file
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)


def _point_certifi_at(monkeypatch, ca_file):
    import certifi
    from modules import network_diagnostics as nd
    monkeypatch.setattr(certifi, "where", lambda: str(ca_file))
    monkeypatch.setattr(nd, "_HTTPS_CTX", None, raising=False)  # drop any cached context
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")


def test_http_check_trusts_a_root_windows_has_not_downloaded(monkeypatch, local_https):
    from modules.network_diagnostics import _http_check
    url, ca_file = local_https
    _point_certifi_at(monkeypatch, ca_file)
    code, latency = _http_check(url)
    assert code == 200
    assert latency >= 0


def test_http_check_still_rejects_an_untrusted_certificate(monkeypatch, local_https, tmp_path):
    """Guard for the fix: trusting more roots must not mean verifying nothing."""
    from modules.network_diagnostics import _http_check
    url, _server_ca = local_https
    other_ca, _ = _make_ca_and_server_cert(tmp_path, "other")
    _point_certifi_at(monkeypatch, other_ca)
    assert _http_check(url) == (0, -1.0)


def test_http_check_detail_returns_the_certificate_failure(monkeypatch, local_https, tmp_path):
    """R5 item 3: the probe-check row needs the reason, so the exception comes back."""
    from modules.error_text import explain
    from modules.network_diagnostics import _http_check_detail
    url, _server_ca = local_https
    other_ca, _ = _make_ca_and_server_cert(tmp_path, "other")
    _point_certifi_at(monkeypatch, other_ca)
    code, ms, exc = _http_check_detail(url)
    assert (code, ms) == (0, -1.0)
    assert exc is not None and explain(exc).kind == "certificate"
