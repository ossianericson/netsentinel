"""modules/connection_timing.py — per-connection setup timing (curl -w style).

DNS → TCP → TLS → first byte, cumulative like curl's time_namelookup /
time_connect / time_appconnect / time_starttransfer, then classified into the
layer that was slow.
"""
from __future__ import annotations

import socket
import ssl
import threading

import pytest

from modules import connection_timing as ct


def _t(dns=10.0, tcp=30.0, tls=60.0, ttfb=50.0, failed="", host="www.example.com"):
    """Build a SetupTiming from per-phase durations (ms)."""
    nl = dns
    co = nl + tcp if tcp is not None else -1.0
    ap = co + tls if (tls is not None and co >= 0) else -1.0
    st = ap + ttfb if (ttfb is not None and ap >= 0) else -1.0
    return ct.SetupTiming(ts=1000.0, host=host, namelookup_ms=nl, connect_ms=co,
                          appconnect_ms=ap, starttransfer_ms=st, failed_stage=failed)


# ── Phases and classification ────────────────────────────────────────────────

def test_import():
    assert callable(ct.measure) and callable(ct.classify)


def test_phases_are_differences_of_cumulative_times():
    t = _t(dns=12, tcp=35, tls=80, ttfb=140)
    assert t.dns_phase == pytest.approx(12)
    assert t.tcp_phase == pytest.approx(35)
    assert t.tls_phase == pytest.approx(80)
    assert t.ttfb_phase == pytest.approx(140)


def test_phase_is_none_when_stage_never_finished():
    t = _t(tcp=None, tls=None, ttfb=None, failed="tcp")
    assert t.tcp_phase is None and t.tls_phase is None and t.ttfb_phase is None


@pytest.mark.parametrize("tcp_ms,expected", [
    (25, 0), (850, 0), (1030, 1), (2100, 1), (3050, 2), (7040, 3), (15100, 4),
])
def test_lost_syns_from_connect_time(tcp_ms, expected):
    # Retransmits at 1, 3, 7, 15 s after the first SYN.
    assert ct.lost_syns(tcp_ms) == expected


def test_healthy_connection_has_no_issues():
    assert ct.classify(_t()) == []


def test_slow_dns_is_a_dns_issue():
    assert ct.classify(_t(dns=1500)) == [ct.ISSUE_DNS]


def test_one_second_jump_between_dns_and_tcp_is_a_lost_syn():
    assert ct.classify(_t(tcp=1040)) == [ct.ISSUE_SYN]


def test_jump_between_tcp_and_tls_is_tls_loss():
    assert ct.classify(_t(tcp=30, tls=1300)) == [ct.ISSUE_TLS]


def test_tls_on_a_slow_link_is_not_flagged():
    # 300 ms RTT satellite-ish link: TLS taking 4 RTTs is normal, not loss.
    assert ct.classify(_t(tcp=300, tls=1100, ttfb=500)) == []


def test_jump_between_tls_and_first_byte_is_slow_server():
    assert ct.classify(_t(ttfb=2500)) == [ct.ISSUE_SERVER]


def test_failed_connect_counts_as_lost_syn():
    assert ct.ISSUE_SYN in ct.classify(_t(tcp=None, tls=None, ttfb=None, failed="tcp"))


def test_failed_dns_is_a_dns_issue():
    t = ct.SetupTiming(ts=1.0, host="x", namelookup_ms=-1, connect_ms=-1,
                       appconnect_ms=-1, starttransfer_ms=-1, failed_stage="dns")
    assert ct.classify(t) == [ct.ISSUE_DNS]


def test_format_timing_reads_like_curl():
    s = ct.format_timing(_t(dns=12, tcp=35, tls=80, ttfb=140))
    assert s == "DNS 12 ms → TCP 35 ms → TLS 80 ms → first byte 140 ms"


def test_format_timing_shows_where_it_failed():
    s = ct.format_timing(_t(tcp=None, tls=None, ttfb=None, failed="tcp"))
    assert s == "DNS 10 ms → TCP failed"


# ── measure() with injected primitives ───────────────────────────────────────

class _Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def test_measure_records_each_stage_with_injected_steps():
    clock = _Clock()

    def resolve(host, port):
        clock.now += 0.012
        return "192.0.2.10"

    def connect(addr, port, timeout):
        clock.now += 1.050          # one lost SYN
        return object()

    def handshake(sock, host, timeout):
        clock.now += 0.080
        return sock

    def first_byte(sock, host, path, timeout):
        clock.now += 0.140

    t = ct.measure("www.example.com", clock=clock, resolve=resolve, connect=connect,
                   handshake=handshake, first_byte=first_byte, close=lambda s: None)
    assert t.failed_stage == ""
    assert t.address == "192.0.2.10"
    assert t.dns_phase == pytest.approx(12)
    assert t.tcp_phase == pytest.approx(1050)
    assert t.tls_phase == pytest.approx(80)
    assert t.ttfb_phase == pytest.approx(140)
    assert ct.classify(t) == [ct.ISSUE_SYN]


def test_measure_stops_at_the_failing_stage():
    clock = _Clock()

    def connect(addr, port, timeout):
        clock.now += 3.0
        raise TimeoutError("timed out")

    t = ct.measure("www.example.com", clock=clock, resolve=lambda h, p: "192.0.2.10",
                   connect=connect, handshake=lambda *a: None, first_byte=lambda *a: None,
                   close=lambda s: None)
    assert t.failed_stage == "tcp"
    assert t.connect_ms == -1 and t.appconnect_ms == -1 and t.starttransfer_ms == -1
    assert t.namelookup_ms >= 0


def test_measure_reports_dns_failure():
    def resolve(host, port):
        raise socket.gaierror("no name")

    t = ct.measure("nope.invalid", resolve=resolve)
    assert t.failed_stage == "dns"


# ── measure() against a real local TLS server ────────────────────────────────

@pytest.fixture
def tls_server(tmp_path):
    """A loopback HTTPS server with a throwaway self-signed certificate."""
    pytest.importorskip("cryptography")
    from datetime import datetime, timedelta, timezone

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=1))
            .sign(key, hashes.SHA256()))
    cert_path, key_path = tmp_path / "c.pem", tmp_path / "k.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                           serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(cert_path), str(key_path))

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    srv.settimeout(0.2)
    stop = threading.Event()

    def _serve():
        while not stop.is_set():
            try:
                conn, _ = srv.accept()
            except OSError:
                continue  # accept timeout — loop to re-check stop
            try:
                with ctx.wrap_socket(conn, server_side=True) as s:
                    s.settimeout(2.0)
                    s.recv(1024)
                    s.sendall(b"HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n")
            except OSError:
                continue  # client went away mid-handshake — next connection

    th = threading.Thread(target=_serve, daemon=True)
    th.start()
    yield srv.getsockname()[1]
    stop.set()
    th.join(1.0)
    srv.close()


def test_measure_real_tls_handshake_on_loopback(tls_server):
    t = ct.measure("localhost", port=tls_server, resolve=lambda h, p: "127.0.0.1",
                   verify=False, timeout=3.0)
    assert t.failed_stage == "", t
    assert 0 <= t.namelookup_ms <= t.connect_ms <= t.appconnect_ms <= t.starttransfer_ms
    assert t.tls_phase is not None and t.tls_phase > 0
    assert ct.classify(t) == []


def test_sub_10ms_phases_keep_a_decimal():
    """A cached name lookup takes well under 1 ms — "DNS 0 ms" reads as broken."""
    assert ct.format_timing(_t(dns=0.3, tcp=4.25, tls=60, ttfb=50)) == (
        "DNS 0.3 ms → TCP 4.2 ms → TLS 60 ms → first byte 50 ms")
