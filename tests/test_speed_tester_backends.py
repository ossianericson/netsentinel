"""Tests for modules/speed_tester_backends.py — see also test_sprint20_splits.py."""

import json
from pathlib import Path

import pytest


class _FakeStdout:
    def __init__(self, lines):
        self._lines = list(lines)
        self.closed = False

    def __iter__(self):
        return iter(self._lines)

    def close(self):
        self.closed = True


class _FakeStderr:
    def __init__(self, text=""):
        self._text = text
        self.closed = False

    def read(self):
        return self._text

    def close(self):
        self.closed = True


class _FakeProc:
    """Mimics subprocess.Popen just enough to drive _run_ookla_cli's cleanup paths."""

    def __init__(self, lines):
        self.stdout = _FakeStdout(lines)
        self.stderr = _FakeStderr("")
        self.killed = False
        self.wait_calls = []

    def poll(self):
        return 0 if self.killed else None

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        self.wait_calls.append(timeout)


def test_run_ookla_cli_cleans_up_process_on_error_event(monkeypatch):
    """A JSON 'error' event must still kill/reap the process and close its pipes."""
    from modules import speed_tester_backends as m

    import platform
    platform.system()  # warm platform's internal subprocess-based cache before patching Popen

    error_line = json.dumps({"type": "error", "message": "boom"}) + "\n"
    fake = _FakeProc([error_line])
    monkeypatch.setattr(m.subprocess, "Popen", lambda *a, **kw: fake)

    with pytest.raises(RuntimeError, match="Ookla CLI error"):
        m._run_ookla_cli(Path("ookla"), server_id=None, on_progress=None)

    assert fake.killed is True
    assert fake.wait_calls, "proc.wait() must be called after kill() to reap the child"
    assert fake.stdout.closed is True
    assert fake.stderr.closed is True


def test_import():
    from modules import speed_tester_backends as m
    assert hasattr(m, "SpeedServer")
    assert hasattr(m, "SpeedTestResult")
    assert hasattr(m, "_find_ookla_cli")
    assert hasattr(m, "_run_ookla_cli")
    assert hasattr(m, "_run_speedtest_cli")
    assert hasattr(m, "_run_python_test")
    assert hasattr(m, "_patch_ssl_for_312")
    # Server discovery moved to speed_tester_servers (S20-7b split)
    import modules.speed_tester_servers as srv
    assert hasattr(srv, "_fetch_servers_python")


def test_speed_server_fields():
    from modules.speed_tester_backends import SpeedServer
    s = SpeedServer(id="42", name="TestNet", city="Berlin",
                    country="DE", host="speedtest.example.com:8080", latency_ms=8.0)
    assert s.id == "42"
    assert s.latency_ms == 8.0


def test_speed_test_result_timestamp():
    from modules.speed_tester_backends import SpeedTestResult
    r = SpeedTestResult(
        download_mbps=50.0, upload_mbps=25.0, ping_ms=10.0,
        server_name="Test", server_city="Paris", server_country="FR",
    )
    assert r.timestamp != ""
    assert r.modem_signal is None


def test_find_ookla_cli_type():
    from modules.speed_tester_backends import _find_ookla_cli
    result = _find_ookla_cli()
    from pathlib import Path
    assert result is None or isinstance(result, Path)


def test_http_ua_string():
    from modules.speed_tester_backends import _HTTP_UA
    assert "speedtest" in _HTTP_UA.lower()


# ── tier 2 (speedtest-cli) live samples ──────────────────────────────────────

class _FakeSpeedtestClient:
    """Mimics speedtest.Speedtest just enough to drive _run_speedtest_cli.

    Mirrors the real 2.1.3 API: download()/upload() take a `callback` that is only
    ever called as callback(index, request_count, start=True|end=True) — it carries
    NO byte counts, which is precisely why a live intra-phase throughput curve is
    impossible on this backend.
    """

    def __init__(self, *_a, **_kw):
        self.results = type("R", (), {"ping": 12.0, "server": {}})()

    def get_servers(self, *_a):
        return {}

    def get_best_server(self):
        return {"latency": 12.0, "sponsor": "Acme", "name": "Springfield",
                "id": "1", "host": "spr.example.com:8080"}

    def download(self, threads=None, callback=None):
        return 120_000_000.0          # 120 Mbps

    def upload(self, threads=None, pre_allocate=True, callback=None):
        return 40_000_000.0           # 40 Mbps


def test_speedtest_cli_backend_emits_a_sample_per_phase(monkeypatch):
    """RULE-T3 regression: tier 2 accepted an on_sample callback and never called it.

    The gauge is driven purely by speed_sample(mbps, phase), so anyone who fell back
    to speedtest-cli got a gauge frozen at zero for the whole test — by construction,
    not by accident. The Ookla (tier 1) and pure-Python (tier 3) backends both emit.

    speedtest-cli cannot give a live curve (its callback carries no byte counts), so
    the contract for this backend is one TRUE sample per phase, at phase completion.
    Never a synthesised curve — a fabricated number on a speed gauge is worse than a
    still needle.
    """
    import sys
    import types

    from modules import speed_tester_backends as m

    fake = types.ModuleType("speedtest")
    fake.Speedtest = _FakeSpeedtestClient
    monkeypatch.setitem(sys.modules, "speedtest", fake)

    samples: list[tuple[float, str]] = []
    m._run_speedtest_cli(None, None, on_sample=lambda mbps, phase: samples.append((mbps, phase)))

    assert samples == [(120.0, "download"), (40.0, "upload")], (
        "tier 2 must emit one real sample per phase; got "
        f"{samples!r}. An empty list means on_sample is accepted and dropped."
    )


# ── S1 (product-surface audit 2026-12-08): a failed test is not a measurement ──

@pytest.mark.parametrize(
    "download_mbps, ping_ms, failed",
    [
        (0.0, 1_800_000.0, True),     # owner's real 2026-10-01 PVDataNet row
        (1.85, 1_800_000.0, True),    # dev DB 2026-06-16 Mediateknik row — only the ping catches it
        (0.0, 12.0, True),            # nothing downloaded
        (-1.0, 12.0, True),           # sentinel "not measured"
        (215.0, 10_000.0, False),     # exactly 10 s is slow, not failed
        (215.0, 10_000.1, True),
        (215.0, 14.0, False),         # an ordinary good test
        (0.4, 35.0, False),           # a terrible but real result is still a result
    ],
)
def test_is_failed_speed_test(download_mbps, ping_ms, failed):
    from modules.speed_tester_backends import is_failed_speed_test
    assert is_failed_speed_test(download_mbps, ping_ms) is failed


def test_is_failed_speed_test_accepts_a_missing_ping():
    from modules.speed_tester_backends import is_failed_speed_test
    assert is_failed_speed_test(120.0, None) is False
    assert is_failed_speed_test(0.0, None) is True


# ── A pinned server that no longer exists ────────────────────────────────────

def test_speedtest_cli_reports_a_pinned_server_that_is_gone(monkeypatch):
    import speedtest
    from modules import speed_tester_backends as m

    class FakeClient:
        def __init__(self, secure=True):
            pass

        def get_servers(self, servers=None):
            raise speedtest.NoMatchedServers()  # its str() is empty

    monkeypatch.setattr(speedtest, "Speedtest", FakeClient)
    with pytest.raises(m.PinnedServerUnavailable, match="6061"):
        m._run_speedtest_cli(server_id="6061", on_progress=None)


def test_ookla_cli_reports_a_pinned_server_that_is_gone(monkeypatch):
    """The CLI prints nothing on stdout and this line on stderr (captured 2026-12-12)."""
    import platform
    from modules import speed_tester_backends as m

    platform.system()
    fake = _FakeProc([])
    fake.stderr = _FakeStderr(
        '{"type":"log","timestamp":"2026-12-12T20:20:57Z","message":"Configuration - '
        'No servers defined (NoServersException)","level":"error"}\n'
    )
    monkeypatch.setattr(m.subprocess, "Popen", lambda *a, **kw: fake)
    with pytest.raises(m.PinnedServerUnavailable, match="6061"):
        m._run_ookla_cli(Path("ookla"), server_id="6061", on_progress=None)


def test_pure_python_backend_runs(monkeypatch):
    """Regression: the S20-7b split left _fetch_servers_python unimported here, so
    the last-resort backend raised NameError on every call."""
    from modules import speed_tester_backends as m

    found = [m.SpeedServer("7", "ISP", "Oslo", "NO", "host:8080", 9.0)]
    monkeypatch.setattr(m, "_measure_download_python", lambda *a, **kw: 90.0)
    monkeypatch.setattr(m, "_measure_upload_python", lambda *a, **kw: 40.0)
    result = m._run_python_test(server_id=None, on_progress=None,
                                fetch_servers=lambda limit: found)
    assert (result.download_mbps, result.server_city) == (90.0, "Oslo")


# ── R3 (regional networks §5.5): no test server reachable = could not test ──────

def test_pure_python_backend_says_no_server_could_be_reached():
    """speedtest.net blocked: the server list cannot be fetched. That is "could not test",
    not a broken test — and it stays a RuntimeError for every existing caller."""
    from modules import speed_tester_backends as m

    def blocked(limit):
        raise RuntimeError("Cannot reach Speedtest server list: [Errno 11001] getaddrinfo failed")

    with pytest.raises(m.SpeedServersUnreachable) as info:
        m._run_python_test(server_id=None, on_progress=None, fetch_servers=blocked)
    assert isinstance(info.value, RuntimeError)


def test_pure_python_backend_with_no_answering_server_says_none_could_be_reached():
    from modules import speed_tester_backends as m

    with pytest.raises(m.SpeedServersUnreachable):
        m._run_python_test(server_id=None, on_progress=None, fetch_servers=lambda limit: [])


def test_speed_test_worker_emits_not_testable_when_no_server_is_reachable(monkeypatch, qt_app):
    """RULE-T2 shape: the worker runs to the end and reports the typed outcome, not error."""
    from modules import speed_tester
    from modules.speed_tester_backends import SpeedServersUnreachable
    from workers.speed_test_worker import SpeedTestWorker

    def unreachable(**kw):
        raise SpeedServersUnreachable("No speed test server answered.")
    monkeypatch.setattr(speed_tester, "run_test", unreachable)

    w = SpeedTestWorker()
    not_testable: list = []
    errors: list = []
    w.not_testable.connect(not_testable.append)
    w.error.connect(errors.append)
    w.run()  # synchronous: the signal contract, without a thread

    assert len(not_testable) == 1 and isinstance(not_testable[0], SpeedServersUnreachable)
    assert errors == []


def test_backends_never_imports_the_servers_module():
    """CodeQL py/cyclic-import (#1681/#1682) counts function-level imports too
    (RULE-LINT5): speed_tester_servers imports this module, so this module must
    not import it back. The cascade passes the server fetcher in instead."""
    import ast
    from pathlib import Path

    src = Path(__file__).resolve().parents[1] / "modules" / "speed_tester_backends.py"
    tree = ast.parse(src.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
        elif isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
    assert "modules.speed_tester_servers" not in imported
