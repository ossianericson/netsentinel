"""
Tests for modules/tls_checker.py — pure logic helpers, no live TLS connections.
"""
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, MagicMock
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from modules.tls_checker import CertInfo, check_cert, check_host_certs


def make_der(subject="example.com", issuer="DigiCert", start=None, end=None, org_only=False) -> bytes:
    """A real certificate: the parsed form Python gives without verification is always empty."""
    oid = NameOID.ORGANIZATION_NAME if org_only else NameOID.COMMON_NAME
    now = datetime.now(timezone.utc)
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(oid, subject)]))
            .issuer_name(x509.Name([x509.NameAttribute(oid, issuer)]))
            .public_key(key.public_key()).serial_number(1)
            .not_valid_before(start or now - timedelta(days=30))
            .not_valid_after(end or now + timedelta(days=90, hours=1))
            .sign(key, hashes.SHA256()))
    return cert.public_bytes(serialization.Encoding.DER)


def _tls_mocks(der):
    """(raw socket, TLS socket) that behave like a CERT_NONE connection presenting ``der``."""
    raw, tls = MagicMock(), MagicMock()
    raw.__enter__.return_value = raw
    raw.__exit__.return_value = False
    tls.__enter__.return_value = tls
    tls.__exit__.return_value = False
    tls.getpeercert.side_effect = lambda binary_form=False: der if binary_form else {}
    return raw, tls


def _check(der, host="example.com"):
    raw, tls = _tls_mocks(der)
    with patch("socket.create_connection", return_value=raw), \
         patch("ssl.SSLContext.wrap_socket", return_value=tls):
        return check_cert(host, 443)


class TestCertInfo:
    def test_default_values(self):
        info = CertInfo(host="example.com", port=443)
        assert info.host == "example.com"
        assert info.port == 443
        assert info.is_expired is False
        assert info.is_self_signed is False
        assert info.error == ""
        assert info.days_remaining == 0

    def test_error_field(self):
        info = CertInfo(host="example.com", port=443, error="Connection refused")
        assert info.error == "Connection refused"

    def test_not_testable_defaults_false(self):
        info = CertInfo(host="example.com", port=443)
        assert info.not_testable is False
        assert info.not_testable_reason == ""


# ── check_cert — mocked TLS ────────────────────────────────────────────────────

class TestCheckCert:

    def test_valid_cert_returns_certinfo(self):
        info = _check(make_der())
        assert (info.host, info.port, info.error) == ("example.com", 443, "")
        assert (info.subject, info.issuer, info.days_remaining) == ("example.com", "DigiCert", 90)
        assert info.is_self_signed is False and info.is_expired is False

    def test_connection_refused_returns_error(self):
        with patch("socket.create_connection", side_effect=ConnectionRefusedError):
            info = check_cert("192.168.1.1", 443, timeout=0.1)
        assert isinstance(info, CertInfo)
        assert info.error == "Connection refused"

    def test_connection_refused_is_not_testable(self):
        """Sprint 5b (C): the CertInfo-drop bug -- a connection-refused host
        used to have error set but verdict empty, which check_host_certs()
        silently dropped from its returned list entirely. Must now be flagged
        not_testable (and carry a verdict) instead of vanishing."""
        with patch("socket.create_connection", side_effect=ConnectionRefusedError):
            info = check_cert("192.168.1.1", 443, timeout=0.1)
        assert info.not_testable is True
        assert info.not_testable_reason != ""
        assert info.verdict != ""

    def test_timeout_returns_error(self):
        import socket as _socket
        with patch("socket.create_connection", side_effect=_socket.timeout("timed out")):
            info = check_cert("192.168.1.1", 8443, timeout=0.1)
        assert isinstance(info, CertInfo)
        assert info.error != "" or info.verdict != ""

    def test_timeout_is_not_testable(self):
        import socket as _socket
        with patch("socket.create_connection", side_effect=_socket.timeout("timed out")):
            info = check_cert("192.168.1.1", 8443, timeout=0.1)
        assert info.not_testable is True

    def test_no_certificate_returned_is_not_testable(self):
        """A completed TLS handshake with no certificate to inspect is also a
        coverage gap, not a confirmed 'this cert is fine' or plain tool error."""
        info = _check(None)
        assert info.not_testable is True
        assert info.not_testable_reason != ""

    def test_ssl_error_stays_plain_error_not_not_testable(self):
        """A TLS-level protocol error means the host WAS reached and answered
        with a genuine, meaningful problem -- must not become not_testable."""
        import ssl as _ssl
        with patch("socket.create_connection", side_effect=_ssl.SSLError("bad handshake")):
            info = check_cert("192.168.1.1", 443, timeout=0.1)
        assert info.not_testable is False
        assert info.error != ""

    def test_self_signed_detection(self):
        assert _check(make_der("self.local", "self.local"), "self.local").is_self_signed is True



# ── check_host_certs — the CertInfo-drop bug ────────────────────────────────────

class TestCheckHostCertsDropBug:
    def test_not_testable_result_is_not_dropped(self):
        """Before the fix: `if not info.error or info.verdict` silently
        discarded any CertInfo with error set but verdict empty -- exactly
        the connection-refused/no-cert cases. An unreachable host must still
        appear in the returned list so the UI/nav layer can report it."""
        with patch("socket.create_connection", side_effect=ConnectionRefusedError):
            results = check_host_certs("192.168.1.1", ports=[443])
        assert len(results) == 1
        assert results[0].not_testable is True

    def test_successful_result_still_included(self):
        raw, tls = _tls_mocks(make_der())
        with patch("socket.create_connection", return_value=raw), \
             patch("ssl.SSLContext.wrap_socket", return_value=tls):
            results = check_host_certs("example.com", ports=[443])
        assert len(results) == 1 and results[0].error == ""
