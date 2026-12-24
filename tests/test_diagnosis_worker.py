"""Tests for workers/diagnosis_worker.py (RULE-T2)."""
import time
import pytest

try:
    from PyQt6.QtWidgets import QApplication
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)


def _cleanup(w):
    app = QApplication.instance()
    try:
        w.deleteLater()
    except RuntimeError:
        pass  # non-fatal — already deleted
    if app:
        for _ in range(3):
            app.processEvents()


def test_import():
    from workers.diagnosis_worker import DiagnosisWorker  # noqa: F401


def test_instantiation():
    from workers.diagnosis_worker import DiagnosisWorker
    w = DiagnosisWorker()
    assert not w.isRunning()
    _cleanup(w)


def test_instantiation_with_args():
    from workers.diagnosis_worker import DiagnosisWorker
    w = DiagnosisWorker(
        gateway_ip="192.168.1.1",
        gateway_mac="aa:bb:cc:dd:ee:ff",
        symptom="slow",
    )
    assert w._gateway_ip == "192.168.1.1"
    assert w._symptom == "slow"
    assert not w.isRunning()
    _cleanup(w)


def test_instantiation_with_store():
    """V6 Sprint 5.1 — store is threaded through so run() can pull
    recent_alerts for correlate()."""
    from workers.diagnosis_worker import DiagnosisWorker
    from unittest.mock import MagicMock
    fake_store = MagicMock()
    w = DiagnosisWorker(store=fake_store)
    assert w._store is fake_store
    _cleanup(w)


def test_signals_exist():
    from workers.diagnosis_worker import DiagnosisWorker
    w = DiagnosisWorker()
    assert hasattr(w, "progress")
    assert hasattr(w, "finished")
    _cleanup(w)


def test_stop_sets_event():
    from workers.diagnosis_worker import DiagnosisWorker
    w = DiagnosisWorker()
    assert not w._stop.is_set()
    w.stop()
    assert w._stop.is_set()
    _cleanup(w)


def test_start_stop_lifecycle(monkeypatch):
    """Worker must stop within 5 s after stop() is called."""
    # Its HTTP checks reached captive.apple.com and connectivitycheck.gstatic.com for
    # real (trust week S9). Slow offline stand-ins keep the worker busy, so stop()
    # still interrupts a running diagnosis.
    from modules import network_diagnostics as _nd

    def _slow_ok(url):
        time.sleep(0.2)
        return 204, 10.0
    monkeypatch.setattr(_nd, "_http_check", _slow_ok)
    monkeypatch.setattr(_nd, "_http_check_detail", lambda url: (*_slow_ok(url), None))
    monkeypatch.setattr(_nd, "icmp_ping", lambda host, timeout=2.0: (time.sleep(0.05), 10.0)[1])
    from workers.diagnosis_worker import DiagnosisWorker
    w = DiagnosisWorker(symptom="slow")
    w.start()
    time.sleep(0.3)
    w.stop()
    finished = w.wait(5000)
    assert finished, "DiagnosisWorker did not stop within 5 s"
    assert not w.isRunning()
    _cleanup(w)


# ── Connection watch wiring (modules/layer_watch.py) ─────────────────────────

def _stub_heavy_steps(monkeypatch):
    """Replace every network-touching step so _run_body() runs offline and fast."""
    from modules import network_diagnostics, rogue_device, stp_detector, storm_analyser
    monkeypatch.setattr(network_diagnostics, "scan", lambda **kw: None)
    monkeypatch.setattr(storm_analyser, "scan", lambda **kw: None)
    monkeypatch.setattr(rogue_device, "scan", lambda *a, **kw: {"devices": []})
    monkeypatch.setattr(stp_detector, "scan", lambda **kw: None)
    from modules import ipv6_health
    monkeypatch.setattr(ipv6_health, "check", lambda: ipv6_health.Ipv6Check())
    from modules import path_mtu
    monkeypatch.setattr(path_mtu, "find_path_mtu", lambda: path_mtu.MtuResult(target="1.1.1.1"))
    # "slow" and "dropping" both watch now; tests that care replace this again.
    from modules import layer_watch
    monkeypatch.setattr(layer_watch, "run_watch",
                        lambda **kw: layer_watch.build_result([], duration_s=kw.get("duration_s", 0)))


def _tcp_drop_watch(duration_s):
    from modules import layer_watch as lw
    rounds = [
        lw.ProbeRound(ts=1_000 + 2 * i, gateway_ping=True, modem_tcp=True, public_ping=True,
                      dns_system=True, dns_direct=True, tcp_internet=(i % 10 != 5), web_check=True)
        for i in range(30)
    ]
    return lw.build_result(rounds, duration_s=duration_s, modem_host="192.168.254.1")


def _run_body_collect(w):
    results, progress = [], []
    w.finished.connect(results.append)
    w.progress.connect(lambda pct, msg: progress.append((pct, msg)))
    w._run_body()
    return results, progress


def test_dropping_symptom_runs_connection_watch_end_to_end(monkeypatch):
    from modules import layer_watch as lw
    from workers.diagnosis_worker import DiagnosisWorker, WATCH_SECONDS
    _stub_heavy_steps(monkeypatch)
    calls = {}

    def fake_run_watch(**kw):
        calls.update(kw)
        kw["progress_cb"](60.0, kw["duration_s"], 2)
        return _tcp_drop_watch(kw["duration_s"])

    monkeypatch.setattr(lw, "run_watch", fake_run_watch)
    w = DiagnosisWorker(gateway_ip="192.168.68.1", symptom="dropping", modem_host="192.168.254.1")
    results, progress = _run_body_collect(w)
    assert calls["duration_s"] == WATCH_SECONDS
    assert calls["gateway_ip"] == "192.168.68.1"
    assert calls["modem_host"] == "192.168.254.1"
    assert any("1:00 left" in m and "2 drops caught" in m for _, m in progress)
    assert len(results) == 1 and results[0] is not None
    assert lw.CAT_TCP in {f.category for f in results[0].findings}
    assert results[0].watch_timeline
    _cleanup(w)


def test_slow_symptom_runs_a_one_minute_watch(monkeypatch):
    """Speed tests stalled under load on the reference line while ping looked
    fine — a slow connection is often one that keeps stalling, so 'slow'
    watches too, for half as long as 'dropping'."""
    from modules import layer_watch as lw
    from workers.diagnosis_worker import DiagnosisWorker, SLOW_WATCH_SECONDS
    _stub_heavy_steps(monkeypatch)
    calls = {}

    def fake_run_watch(**kw):
        calls.update(kw)
        return _tcp_drop_watch(kw["duration_s"])

    monkeypatch.setattr(lw, "run_watch", fake_run_watch)
    w = DiagnosisWorker(symptom="slow", modem_host="192.168.254.1")
    results, _ = _run_body_collect(w)
    assert SLOW_WATCH_SECONDS == 60.0
    assert calls["duration_s"] == SLOW_WATCH_SECONDS
    assert calls["modem_host"] == "192.168.254.1"
    assert results[0].watch_timeline
    _cleanup(w)


def test_no_connection_symptom_does_not_watch(monkeypatch):
    from modules import layer_watch as lw
    from workers.diagnosis_worker import DiagnosisWorker
    _stub_heavy_steps(monkeypatch)
    monkeypatch.setattr(lw, "run_watch", lambda **kw: pytest.fail("no watch without a connection"))
    w = DiagnosisWorker(symptom="noconn")
    results, _ = _run_body_collect(w)
    assert results and results[0] is not None
    assert results[0].watch_timeline == ""
    _cleanup(w)


def test_verify_fix_reruns_only_the_watch(monkeypatch):
    from modules import layer_watch as lw, network_diagnostics
    from workers.diagnosis_worker import DiagnosisWorker, VERIFY_WATCH_SECONDS
    _stub_heavy_steps(monkeypatch)
    monkeypatch.setattr(network_diagnostics, "scan",
                        lambda **kw: pytest.fail("focused watch re-check must skip diagnostics"))
    seen = {}
    monkeypatch.setattr(lw, "run_watch",
                        lambda **kw: seen.setdefault("d", kw["duration_s"]) and _tcp_drop_watch(kw["duration_s"]))
    w = DiagnosisWorker(focused_on=lw.CAT_TCP)
    results, _ = _run_body_collect(w)
    assert seen["d"] == VERIFY_WATCH_SECONDS
    assert lw.CAT_TCP in {f.category for f in results[0].findings}
    _cleanup(w)


def test_configured_modem_host_reads_hardware_hub_instances(monkeypatch):
    """The page's modem lookup must work on the real instance shape (RULE-DBG5)."""
    from ui.pages import diagnosis_page
    from ui.widgets import hub_helpers
    monkeypatch.setattr(hub_helpers, "_load_instances", lambda: [
        {"id": "a", "path": "C:/x/plugins/deco_plugin.py", "ip": "192.168.68.1", "name": "Deco XE75"},
        {"id": "b", "path": "C:/x/plugins/zte_plugin.py", "ip": "192.168.254.1", "name": "ZTE MC889"},
    ])
    assert diagnosis_page._configured_modem_host() == "192.168.254.1"
    monkeypatch.setattr(hub_helpers, "_load_instances", lambda: [])
    assert diagnosis_page._configured_modem_host() is None


# ── Phase 1b: live ladder feed + "Stop watching — show results" ──────────────

def test_watch_rounds_are_emitted_live(monkeypatch):
    from modules import layer_watch as lw
    from workers.diagnosis_worker import DiagnosisWorker
    _stub_heavy_steps(monkeypatch)
    sentinel = object()

    def fake_run_watch(**kw):
        kw["round_cb"](sentinel)
        kw["round_cb"](sentinel)
        return _tcp_drop_watch(kw["duration_s"])

    monkeypatch.setattr(lw, "run_watch", fake_run_watch)
    w = DiagnosisWorker(symptom="dropping")
    live = []
    w.watch_round.connect(live.append)
    _run_body_collect(w)
    assert live == [sentinel, sentinel]
    _cleanup(w)


def test_finish_watch_early_keeps_the_diagnosis(monkeypatch):
    from modules import layer_watch as lw
    from workers.diagnosis_worker import DiagnosisWorker
    _stub_heavy_steps(monkeypatch)
    w = DiagnosisWorker(symptom="dropping")

    def fake_run_watch(**kw):
        w.finish_watch_early()                 # user clicks mid-watch
        assert kw["stop_event"].is_set()       # the watch loop sees it
        return _tcp_drop_watch(kw["duration_s"])

    monkeypatch.setattr(lw, "run_watch", fake_run_watch)
    results, _ = _run_body_collect(w)
    assert not w._stop.is_set()
    assert results and results[0] is not None
    assert lw.CAT_TCP in {f.category for f in results[0].findings}
    _cleanup(w)


def test_stop_also_ends_the_watch_and_cancels():
    from workers.diagnosis_worker import DiagnosisWorker
    w = DiagnosisWorker(symptom="dropping")
    w.stop()
    assert w._stop.is_set() and w._watch_stop.is_set()
    _cleanup(w)



# ── IPv6 check (modules/ipv6_health.py) ──────────────────────────────────────

def _ipv6_fallback_check():
    from modules import ipv6_health
    fb = ipv6_health.FallbackResult(host="www.example.com", first_family="ipv6",
                                    system_ms=270.0, ipv4_ms=20.0, ipv6_ms=-1.0)
    return ipv6_health.Ipv6Check(fallback=fb)


def test_diagnosis_runs_the_ipv6_check(monkeypatch):
    from modules import ipv6_health
    from workers.diagnosis_worker import DiagnosisWorker
    _stub_heavy_steps(monkeypatch)
    monkeypatch.setattr(ipv6_health, "check", _ipv6_fallback_check)
    w = DiagnosisWorker(symptom="slow")
    results, progress = _run_body_collect(w)
    assert ipv6_health.CAT_IPV6_FALLBACK in {f.category for f in results[0].findings}
    assert any("IPv6" in m for _, m in progress)
    _cleanup(w)


def test_verify_ipv6_fix_reruns_only_the_ipv6_check(monkeypatch):
    from modules import ipv6_health, layer_watch as lw, network_diagnostics
    from workers.diagnosis_worker import DiagnosisWorker
    _stub_heavy_steps(monkeypatch)
    monkeypatch.setattr(network_diagnostics, "scan",
                        lambda **kw: pytest.fail("IPv6 re-check must skip diagnostics"))
    monkeypatch.setattr(lw, "run_watch", lambda **kw: pytest.fail("IPv6 re-check must skip the watch"))
    monkeypatch.setattr(ipv6_health, "check", _ipv6_fallback_check)
    w = DiagnosisWorker(focused_on=ipv6_health.CAT_IPV6_FALLBACK)
    results, _ = _run_body_collect(w)
    assert ipv6_health.CAT_IPV6_FALLBACK in {f.category for f in results[0].findings}
    _cleanup(w)


def test_verify_watch_fix_skips_the_ipv6_check(monkeypatch):
    from modules import ipv6_health, layer_watch as lw
    from workers.diagnosis_worker import DiagnosisWorker
    _stub_heavy_steps(monkeypatch)
    monkeypatch.setattr(ipv6_health, "check", lambda: pytest.fail("watch re-check must skip IPv6"))
    monkeypatch.setattr(lw, "run_watch", lambda **kw: _tcp_drop_watch(kw["duration_s"]))
    w = DiagnosisWorker(focused_on=lw.CAT_TCP)
    results, _ = _run_body_collect(w)
    assert results[0] is not None
    _cleanup(w)



# ── Path MTU (modules/path_mtu.py) ───────────────────────────────────────────

def _mtu_1440():
    from modules import path_mtu
    return path_mtu.MtuResult(target="1.1.1.1", payload=1412, mtu=1440)


def test_slow_symptom_runs_the_path_mtu_test(monkeypatch):
    from modules import path_mtu
    from workers.diagnosis_worker import DiagnosisWorker
    _stub_heavy_steps(monkeypatch)
    monkeypatch.setattr(path_mtu, "find_path_mtu", _mtu_1440)
    w = DiagnosisWorker(symptom="slow")
    results, _ = _run_body_collect(w)
    assert path_mtu.CAT_MTU in {f.category for f in results[0].findings}
    assert results[0].metrics["path_mtu"] == 1440
    _cleanup(w)


def test_no_connection_symptom_skips_the_path_mtu_test(monkeypatch):
    from modules import path_mtu
    from workers.diagnosis_worker import DiagnosisWorker
    _stub_heavy_steps(monkeypatch)
    monkeypatch.setattr(path_mtu, "find_path_mtu", lambda: pytest.fail("MTU test needs a connection"))
    w = DiagnosisWorker(symptom="noconn")
    results, _ = _run_body_collect(w)
    assert results[0] is not None
    _cleanup(w)


def test_verify_mtu_fix_reruns_only_the_mtu_test(monkeypatch):
    from modules import ipv6_health, network_diagnostics, path_mtu
    from workers.diagnosis_worker import DiagnosisWorker
    _stub_heavy_steps(monkeypatch)
    monkeypatch.setattr(network_diagnostics, "scan", lambda **kw: pytest.fail("skip diagnostics"))
    monkeypatch.setattr(ipv6_health, "check", lambda: pytest.fail("skip IPv6"))
    monkeypatch.setattr(path_mtu, "find_path_mtu", _mtu_1440)
    w = DiagnosisWorker(focused_on=path_mtu.CAT_MTU)
    results, _ = _run_body_collect(w)
    assert path_mtu.CAT_MTU in {f.category for f in results[0].findings}
    _cleanup(w)
