"""Probe timings must use a high-resolution clock.

``time.monotonic`` ticks every ~15.6 ms on Windows, so a LAN connect or DNS
answer measured with it reads "0 ms" or jumps in 15/31/47 ms steps — the
connection ladder showed exactly that. ``time.perf_counter`` is sub-microsecond.
"""
from __future__ import annotations

import socket
import threading

import pytest

from modules import layer_watch as lw
from modules import utils_net


class _Clock:
    """Fake clock: successive calls return the given values."""

    def __init__(self, *values: float):
        self._values = list(values)

    def __call__(self) -> float:
        return self._values.pop(0)


class _Conn:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_tcp_probe_times_with_perf_counter(monkeypatch):
    monkeypatch.setattr(utils_net.time, "perf_counter", _Clock(10.0, 10.0042))
    monkeypatch.setattr(utils_net.time, "monotonic", lambda: 5.0)
    monkeypatch.setattr(utils_net.socket, "create_connection", lambda *a, **k: _Conn())
    ok, ms, err = utils_net.tcp_probe("192.0.2.1", 443)
    assert ok and err == ""
    assert ms == pytest.approx(4.2)


def test_timed_job_times_with_perf_counter(monkeypatch):
    monkeypatch.setattr(lw.time, "perf_counter", _Clock(20.0, 20.0007))
    monkeypatch.setattr(lw.time, "monotonic", lambda: 5.0)
    ok, ms = lw._timed_job(lambda: True)
    assert ok
    assert ms == pytest.approx(0.7)


def test_localhost_connect_is_measured_below_one_clock_tick():
    """Real clock: a loopback connect takes well under 1 ms. With the 15.6 ms
    monotonic tick every sample was 0.0 or ~15.6; with perf_counter they are
    small positive numbers."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(64)
    port = srv.getsockname()[1]
    stop = threading.Event()

    def _accept():
        srv.settimeout(0.2)
        while not stop.is_set():
            try:
                c, _ = srv.accept()
                c.close()
            except OSError:
                continue  # accept timeout — loop to re-check stop

    t = threading.Thread(target=_accept, daemon=True)
    t.start()
    try:
        samples = [utils_net.tcp_probe("127.0.0.1", port, timeout=2.0)[1] for _ in range(20)]
    finally:
        stop.set()
        t.join(1.0)
        srv.close()
    assert all(ms >= 0 for ms in samples)
    assert any(0.0 < ms < 5.0 for ms in samples), samples


# ── network_diagnostics: Health Check / Probe Targets HTTP and DNS timings ────

class _Resp:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n=-1):
        return b""


class _UdpSock:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def settimeout(self, t):
        pass  # fake socket: nothing to configure

    def sendto(self, data, addr):
        return len(data)

    def recvfrom(self, n):
        return b"\x00" * 17, ("192.0.2.53", 53)   # header + empty question, no answer


def test_http_check_times_with_perf_counter(monkeypatch):
    from modules import network_diagnostics as nd

    monkeypatch.setattr(nd.time, "perf_counter", _Clock(30.0, 30.0123))
    monkeypatch.setattr(nd.time, "monotonic", lambda: 5.0)
    monkeypatch.setattr(nd.urllib.request, "urlopen", lambda *a, **k: _Resp())
    code, ms = nd._http_check("https://192.0.2.1")
    assert code == 200
    assert ms == pytest.approx(12.3)


def test_system_dns_latency_times_with_perf_counter(monkeypatch):
    from modules import network_diagnostics as nd

    monkeypatch.setattr(nd.time, "perf_counter", _Clock(40.0, 40.0015))
    monkeypatch.setattr(nd.time, "monotonic", lambda: 5.0)
    monkeypatch.setattr(nd.socket, "gethostbyname", lambda name: "192.0.2.5")
    ms, ip = nd._dns_latency("example.com", None)
    assert ip == "192.0.2.5"
    assert ms == pytest.approx(1.5)


def test_server_dns_latency_times_with_perf_counter(monkeypatch):
    from modules import network_diagnostics as nd

    monkeypatch.setattr(nd.time, "perf_counter", _Clock(50.0, 50.0021))
    monkeypatch.setattr(nd.time, "monotonic", lambda: 5.0)
    monkeypatch.setattr(nd.socket, "socket", lambda *a, **k: _UdpSock())
    ms, _ip = nd._dns_latency("example.com", "192.0.2.53")
    assert ms == pytest.approx(2.1)