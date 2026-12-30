"""modules/https_trust.py — public sites that Windows has not met yet (RULE-NET3).

The real handshake against an unknown root is in tests/test_network_diagnostics.py; here: every
``urlopen()`` gets the same roots, nothing is trusted blindly, and each way to start the app asks
for it.
"""
from __future__ import annotations

import ast
import http.client
import ssl
import urllib.request
from pathlib import Path

import pytest

from modules import https_trust
from tests.test_network_diagnostics import _make_ca_and_server_cert, _point_certifi_at
from tests.test_network_diagnostics import local_https as _local_https

local_https = _local_https      # the fixture: an HTTPS server whose root is in no system store


@pytest.fixture
def as_at_the_start(monkeypatch):
    monkeypatch.setattr(ssl, "_create_default_https_context", ssl._create_default_https_context)
    https_trust.trust_public_roots()


def test_the_context_verifies(monkeypatch):
    monkeypatch.setattr(https_trust, "_context", None)
    ctx = https_trust.https_context()
    assert ctx.verify_mode is ssl.CERT_REQUIRED and ctx.check_hostname
    assert https_trust.https_context() is ctx, "read once, not for every request"


def test_a_request_leaves_alone_what_other_requests_are_reading(monkeypatch, as_at_the_start):
    """``http.client`` writes its ALPN list into the context before every connection. With one
    context for all, another thread could be reading the old list at that moment."""
    monkeypatch.setattr(https_trust, "_context", None)
    https_trust.https_context()
    written = []
    monkeypatch.setattr(ssl.SSLContext, "set_alpn_protocols", lambda _self, protocols: written.append(protocols))
    assert http.client.HTTPSConnection("example.net")._context is https_trust.https_context()
    assert not written


def test_every_download_trusts_a_root_that_windows_has_not_met(monkeypatch, local_https, as_at_the_start):
    url, ca_file = local_https
    _point_certifi_at(monkeypatch, ca_file)
    with urllib.request.urlopen(url, timeout=5) as resp:        # no context of its own, as in most modules
        assert resp.status == 200


def test_and_still_refuses_an_untrusted_certificate(monkeypatch, local_https, as_at_the_start, tmp_path):
    url, _ca = local_https
    other_ca, _ = _make_ca_and_server_cert(tmp_path, "other")
    _point_certifi_at(monkeypatch, other_ca)
    with pytest.raises(OSError, match="(?i)certificate"):
        urllib.request.urlopen(url, timeout=5)


def test_a_company_s_own_root_is_known_where_openssl_does_not_look(monkeypatch, local_https, tmp_path):
    """The AppImage is built on Ubuntu, so its OpenSSL looks in Ubuntu's places. On Fedora and openSUSE those do not
    exist, and an address with the company's own certificate was called "from an authority that this PC does not trust"."""
    _url, ca_file = local_https
    nowhere = ssl.DefaultVerifyPaths(None, None, "SSL_CERT_FILE", "/nowhere/cert.pem", "SSL_CERT_DIR", "/nowhere/certs")
    monkeypatch.setattr(ssl, "get_default_verify_paths", lambda: nowhere)
    monkeypatch.setattr(https_trust, "_LINUX_LISTS", (str(tmp_path / "not-this-one.crt"), str(ca_file)))
    assert _root_of(ca_file) in https_trust.public_context().get_ca_certs(binary_form=True)


def test_and_openssl_s_own_place_wins_where_there_is_one(monkeypatch, local_https):
    _url, ca_file = local_https
    there = ssl.DefaultVerifyPaths("/etc/ssl/cert.pem", None, "SSL_CERT_FILE", "/etc/ssl/cert.pem", "SSL_CERT_DIR", "")
    monkeypatch.setattr(ssl, "get_default_verify_paths", lambda: there)
    monkeypatch.setattr(https_trust, "_LINUX_LISTS", (str(ca_file),))
    assert _root_of(ca_file) not in https_trust.public_context().get_ca_certs(binary_form=True)


def test_a_timed_connection_trusts_it_too(monkeypatch, local_https):
    """What's Wrong? called this "packets lost in the secure handshake" and blamed the line."""
    from urllib.parse import urlsplit
    from modules import connection_timing as ct
    url, ca_file = local_https
    port = urlsplit(url).port
    _point_certifi_at(monkeypatch, ca_file)
    assert ct.measure("127.0.0.1", port).failed_stage != "tls"


def test_a_refused_handshake_is_no_packet_loss(monkeypatch, local_https, tmp_path):
    from urllib.parse import urlsplit
    from modules import connection_timing as ct
    from modules import layer_watch as lw
    from modules.layer_watch_findings import watch_findings
    url, _ca = local_https
    port = urlsplit(url).port
    other_ca, _ = _make_ca_and_server_cert(tmp_path, "other")
    _point_certifi_at(monkeypatch, other_ca)
    refused = ct.measure("127.0.0.1", port)
    assert refused.failed_stage == "tls" and ct.classify(refused) == [ct.ISSUE_REFUSED]
    silent = ct.SetupTiming(ts=0, host="x", namelookup_ms=1, connect_ms=20, appconnect_ms=-1,
                            starttransfer_ms=-1, failed_stage="tls", failed_ms=8020)
    assert ct.classify(silent) == [ct.ISSUE_TLS]
    fine = [lw.ProbeRound(ts=float(i), gateway_ping=True, modem_tcp=None, public_ping=True, dns_system=True,
                          dns_direct=True, tcp_internet=True, web_check=True) for i in range(10)]
    [finding] = watch_findings(lw.build_result(fine, duration_s=20, setup_timings=[refused] * 5))
    assert finding.headline == "Secure connections are refused"
    assert "date and time" in finding.remediation and "ISP" not in finding.remediation


def test_no_module_asks_only_windows():
    """A context of its own is for the certificates on the home network, which nobody can verify."""
    alone = []
    root = Path(__file__).resolve().parent.parent
    for folder in ("modules", "workers", "ui", "plugins"):
        for path in sorted((root / folder).rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)):
                text = ast.unparse(node)
                if "create_default_context(" in text and "verify_mode = " not in text:
                    alone.append(f"{path.relative_to(root).as_posix()}::{node.name}")
    assert alone == ["modules/https_trust.py::public_context"]


def _root_of(ca_file) -> bytes:
    return ssl.PEM_cert_to_DER_cert(Path(ca_file).read_text(encoding="ascii"))


@pytest.mark.parametrize("starttls", [False, True])
def test_a_mail_server_with_such_a_root_gets_the_mail(starttls, monkeypatch, tmp_path):
    from modules import notification_channels as nc
    from modules.notification_router import EmailChannel
    used = []
    ca_file, _ = _make_ca_and_server_cert(tmp_path, "mail")
    _point_certifi_at(monkeypatch, ca_file)

    class _Server:
        def __init__(self, *_a, context=None, **_k):
            used.append(context)

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def starttls(self, context):
            used[:] = [context]

        def ehlo(self):
            """Nothing to answer."""

        sendmail = lambda self, *_a: {}     # noqa: E731

    monkeypatch.setattr(nc.smtplib, "SMTP", _Server)
    monkeypatch.setattr(nc.smtplib, "SMTP_SSL", _Server)
    channel = EmailChannel(smtp_host="smtp.example.net", smtp_port=465, use_tls=starttls,
                           to_addrs=["me@example.net"], from_addr="me@example.net")
    assert nc.send_plain_email(channel, "Subject", "Text")
    [ctx] = used
    assert _root_of(ca_file) in ctx.get_ca_certs(binary_form=True) and ctx.verify_mode is ssl.CERT_REQUIRED
    assert ctx is not https_trust.https_context(), "that one says \"http/1.1\", which a mail server may refuse"


@pytest.mark.parametrize("entry", ["app.py", "cli.py", "svc.py"])
def test_each_way_to_start_the_app_asks_for_it(entry):
    source = (Path(__file__).resolve().parent.parent / entry).read_text(encoding="utf-8")
    main = next(n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef) and n.name == "main")
    called = {n.func.id for n in ast.walk(main) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "trust_public_roots" in called
