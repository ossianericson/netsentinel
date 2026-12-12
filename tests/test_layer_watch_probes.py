"""Tests for modules/layer_watch_probes.py — the connection watch's real network probes.

Split out of modules/layer_watch.py (Probe Targets audit D3). layer_watch imports the
helpers back, so ``monkeypatch.setattr(layer_watch, "_web_check", ...)`` still reaches
the probe loop; these tests pin that contract and the helpers' own behaviour.
"""
from __future__ import annotations

import socket
import struct
from contextlib import nullcontext
from types import SimpleNamespace

from modules import layer_watch as watch
from modules import layer_watch_probes as probes


def test_layer_watch_uses_the_split_out_helpers():
    for name in ("_dns_answers", "_web_check", "_ipv4_or_none",
                 "find_modem_host", "DNS_QUERY_NAME", "NCSI_URL"):
        assert getattr(watch, name) is getattr(probes, name), name


def test_probes_module_does_not_import_layer_watch():
    """CodeQL counts function-level imports in cycles too (RULE-LINT5)."""
    import ast
    from pathlib import Path

    tree = ast.parse(Path(probes.__file__).read_text(encoding="utf-8"))
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    imported |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert "modules.layer_watch" not in imported


class _FakeUdp:
    """Answers the A query it was sent, echoing its transaction id unless told otherwise."""

    def __init__(self, *, rcode=0, ancount=1, id_delta=0, fail=False):
        self.rcode, self.ancount, self.id_delta, self.fail = rcode, ancount, id_delta, fail
        self.sent_to = None
        self._query = b""

    def __call__(self, *_a, **_k):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def settimeout(self, _t):
        pass  # the fake never blocks

    def sendto(self, data, addr):
        self._query, self.sent_to = data, addr

    def recvfrom(self, _n):
        if self.fail:
            raise socket.timeout("timed out")
        tid = (struct.unpack(">H", self._query[:2])[0] + self.id_delta) & 0xFFFF
        return struct.pack(">HHHH", tid, 0x8180 | self.rcode, 1, self.ancount) + b"\0" * 4, None


def test_dns_answers_true_for_a_matching_answer(monkeypatch):
    fake = _FakeUdp()
    monkeypatch.setattr(probes.socket, "socket", fake)
    assert probes._dns_answers("www.example.com", "192.0.2.53")
    assert fake.sent_to == ("192.0.2.53", 53)


def test_dns_answers_false_for_nxdomain_empty_answer_wrong_id_or_timeout(monkeypatch):
    for fake in (_FakeUdp(rcode=3), _FakeUdp(ancount=0), _FakeUdp(id_delta=1), _FakeUdp(fail=True)):
        monkeypatch.setattr(probes.socket, "socket", fake)
        assert not probes._dns_answers("www.example.com", "192.0.2.53")


def test_system_dns_goes_through_layer_watchs_dns_answers(monkeypatch):
    """_system_dns_ok stays in layer_watch so patching layer_watch._dns_answers reaches it."""
    monkeypatch.setattr(watch, "_dns_answers", lambda name, server: server == "192.0.2.53")
    assert watch._system_dns_ok("192.0.2.53")
    assert not watch._system_dns_ok("192.0.2.54")


def test_system_dns_without_a_server_uses_the_os_resolver(monkeypatch):
    monkeypatch.setattr(probes.socket, "getaddrinfo", lambda *_a, **_k: [("ok",)])
    assert watch._system_dns_ok(None)

    def _fail(*_a, **_k):
        raise socket.gaierror("no name")

    monkeypatch.setattr(probes.socket, "getaddrinfo", _fail)
    assert not watch._system_dns_ok(None)


def test_web_check_needs_the_ncsi_body_and_rejects_a_portal_redirect(monkeypatch):
    def respond(body=b"Microsoft Connect Test", final=probes.NCSI_URL):
        resp = SimpleNamespace(status=200, geturl=lambda: final, read=lambda _n: body)
        return lambda _req, **_k: nullcontext(resp)

    monkeypatch.setattr(probes.urllib.request, "urlopen", respond())
    assert probes._web_check()
    monkeypatch.setattr(probes.urllib.request, "urlopen", respond(body=b"<html>login"))
    assert not probes._web_check()
    monkeypatch.setattr(probes.urllib.request, "urlopen", respond(final="http://portal.example/login"))
    assert not probes._web_check()


def test_find_modem_host_skips_the_gateway_subnet_and_prefers_the_configured_address():
    asked = []

    def tcp(host, port, timeout):
        asked.append(host)
        return (host in ("192.168.254.1", "10.9.9.9"), 1.0, "")

    assert probes.find_modem_host("192.168.1.1", tcp_fn=tcp) == ("192.168.254.1", 80)
    assert not {"192.168.1.1", "192.168.1.254"} & set(asked)
    assert probes.find_modem_host("192.168.1.1", configured="10.9.9.9", tcp_fn=tcp) == ("10.9.9.9", 80)


def test_ipv4_or_none():
    assert probes._ipv4_or_none("192.0.2.1") == "192.0.2.1"
    assert probes._ipv4_or_none("example.com") is None
