"""Optional load test during the connection watch (item 8).

Failures on the reference line were worse under load, so the watch can run a
short download burst part-way through and compare the probes that ran during
it with the rest. The burst is capped in bytes — the line is mobile.
"""
from __future__ import annotations

import io
import threading

import pytest

from modules import layer_watch as lw
from modules import layer_watch_findings as lwf
from modules import load_burst as lb
from modules.layer_watch import ProbeRound


# ── load_burst.run_burst ─────────────────────────────────────────────────────

class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def _opener(clock, chunk=64 * 1024, seconds_per_chunk=0.1):
    def open_url(url, timeout):
        class _Resp(io.RawIOBase):
            def read(self, n=-1):
                clock.now += seconds_per_chunk
                return b"x" * chunk

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        return _Resp()
    return open_url


def test_import():
    assert callable(lb.run_burst)


def test_burst_runs_for_its_duration_and_reports_throughput():
    clock = _Clock()
    r = lb.run_burst(duration_s=2.0, streams=1, open_url=_opener(clock), clock=clock)
    assert r.error == ""
    assert r.seconds == pytest.approx(2.0, abs=0.11)
    assert r.bytes == pytest.approx(64 * 1024 * 20, rel=0.06)
    assert r.mbps == pytest.approx(r.bytes * 8 / 1e6 / r.seconds)


def test_burst_stops_at_the_byte_cap():
    clock = _Clock()
    r = lb.run_burst(duration_s=60.0, streams=1, max_bytes=1_000_000,
                     open_url=_opener(clock), clock=clock)
    assert r.bytes <= 1_000_000 + 64 * 1024
    assert r.seconds < 60.0
    assert r.capped


def test_burst_stops_when_asked():
    clock = _Clock()
    stop = threading.Event()
    stop.set()
    r = lb.run_burst(duration_s=60.0, streams=1, stop_event=stop, open_url=_opener(clock), clock=clock)
    assert r.bytes == 0


def test_burst_failure_is_reported_not_raised():
    def boom(url, timeout):
        raise OSError("network down")
    r = lb.run_burst(duration_s=1.0, streams=2, open_url=boom, clock=_Clock())
    assert r.bytes == 0 and r.error


# ── Throttle signature (regional-networks plan 5.5a, pattern P-B) ─────────────
# Russia throttles some hosts (Cloudflare among them) to ~16 KB per connection: every
# stream connects fast, gets the same few KB, then stalls until the read times out.

def _stalling_opener(clock, stall_after=16 * 1024, chunk=8 * 1024, connect_s=0.0):
    """Every connection delivers ``stall_after`` bytes, then the read times out."""
    def open_url(url, timeout):
        clock.now += connect_s
        sent = [0]

        class _Resp(io.RawIOBase):
            def read(self, n=-1):
                if sent[0] >= stall_after:
                    raise TimeoutError("The read operation timed out")
                part = min(chunk, stall_after - sent[0])
                sent[0] += part
                return b"x" * part

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        return _Resp()
    return open_url


def test_every_stream_stalling_at_16_kb_is_not_testable_with_a_reason():
    clock = _Clock()
    r = lb.run_burst(duration_s=15.0, streams=4, open_url=_stalling_opener(clock), clock=clock)
    assert r.not_testable
    assert r.not_testable_reason == lb.THROTTLE_REASON
    assert "Probe Targets" in r.not_testable_reason
    assert len(r.streams) == 4 and all(s.stalled for s in r.streams)


def test_a_slow_but_flowing_server_still_gives_a_number():
    clock = _Clock()
    r = lb.run_burst(duration_s=2.0, streams=4,
                     open_url=_opener(clock, chunk=1024, seconds_per_chunk=0.05), clock=clock)
    assert not r.not_testable and r.not_testable_reason == ""
    assert r.bytes > 0 and r.mbps > 0


def test_a_stall_after_a_large_transfer_is_not_the_throttle():
    clock = _Clock()
    r = lb.run_burst(duration_s=15.0, streams=4,
                     open_url=_stalling_opener(clock, stall_after=2_000_000, chunk=64 * 1024),
                     clock=clock)
    assert not r.not_testable
    assert r.mbps > 0


def test_a_slow_connect_then_a_stall_is_not_the_throttle():
    """A congested line can also stall; the throttle signature needs a fast first byte."""
    clock = _Clock()
    r = lb.run_burst(duration_s=15.0, streams=4,
                     open_url=_stalling_opener(clock, connect_s=3.0), clock=clock)
    assert not r.not_testable


def test_streams_stalling_at_very_different_sizes_are_not_the_throttle():
    clock = _Clock()
    sizes = iter([4 * 1024, 60 * 1024, 4 * 1024, 60 * 1024])
    lock = threading.Lock()

    def open_url(url, timeout):
        with lock:
            size = next(sizes, 60 * 1024)
        return _stalling_opener(clock, stall_after=size)(url, timeout)
    r = lb.run_burst(duration_s=15.0, streams=4, open_url=open_url, clock=clock)
    assert not r.not_testable


def test_a_throttled_load_test_shows_its_reason_never_a_speed():
    rounds = _rounds_with_load(lambda i: False, lambda i: False)
    load = lb.BurstResult(start_ts=1030.0, seconds=5.2, bytes=65_536, mbps=0.1,
                          not_testable=True, not_testable_reason=lb.THROTTLE_REASON)
    res = lw.build_result(rounds, duration_s=80, load=load)
    line = next(x for x in lwf.format_timeline(res).splitlines() if x.startswith("Load test"))
    assert "Mbit/s" not in line and lb.THROTTLE_REASON in line
    found = lwf.watch_findings(res)
    assert lw.CAT_LOAD not in [f.category for f in found]
    note = next(f for f in found if f.category == lwf.CAT_LOAD_LIMITED)
    assert note.severity == "INFO"
    assert "Mbit/s" not in note.detail and "Probe Targets" in note.remediation


# ── Watch integration ────────────────────────────────────────────────────────

class _FakeClock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def sleep(self, s):
        self.now += max(s, 0.0)


def _ok(ts, **kw):
    f = dict(gateway_ping=True, modem_tcp=True, public_ping=True, dns_system=True,
             dns_direct=True, tcp_internet=True, web_check=True)
    f.update(kw)
    return ProbeRound(ts=ts, **f)


def test_watch_marks_rounds_inside_the_load_window():
    clock = _FakeClock()
    ran = []

    def load_fn(stop_event, duration_s):
        ran.append(duration_s)
        return lb.BurstResult(start_ts=0, seconds=duration_s, bytes=10_000_000, mbps=40.0)

    res = lw.run_watch(duration_s=40, interval_s=2, round_fn=lambda: _ok(clock.now),
                       clock=clock.monotonic, sleep=clock.sleep,
                       load_fn=load_fn, load_start_s=10, load_seconds=10)
    marked = [r.under_load for r in res.rounds]
    assert ran == [10]
    assert sum(marked) == 5                       # rounds at +10, +12, … +18 s
    assert marked[:5] == [False] * 5
    assert res.load is not None and res.load.mbps == 40.0


def test_burst_that_ends_early_marks_only_the_rounds_it_covered():
    # A fast line reaches the 50 MB cap in a few seconds; rounds after that
    # were idle and must not count as "under load".
    clock = _FakeClock()

    def load_fn(stop_event, duration_s):
        return lb.BurstResult(start_ts=0, seconds=4.0, bytes=50_000_000, mbps=100.0, capped=True)

    res = lw.run_watch(duration_s=40, interval_s=2, round_fn=lambda: _ok(clock.now),
                       clock=clock.monotonic, sleep=clock.sleep,
                       load_fn=load_fn, load_start_s=10, load_seconds=15)
    assert sum(r.under_load for r in res.rounds) == 2   # rounds at +10 and +12 s only


def test_watch_without_load_fn_marks_nothing():
    clock = _FakeClock()
    res = lw.run_watch(duration_s=10, interval_s=2, round_fn=lambda: _ok(clock.now),
                       clock=clock.monotonic, sleep=clock.sleep)
    assert not any(r.under_load for r in res.rounds) and res.load is None


def _rounds_with_load(fail_under_load, fail_idle, n=40, load=range(15, 25)):
    """Each round: 3 TCP connects; failures are marked as lost SYNs (-1 ms)."""
    rounds = []
    for i in range(n):
        under = i in load
        bad = (fail_under_load if under else fail_idle)(i)
        ms = {"a": -1.0 if bad else 30.0, "b": 30.0, "c": 30.0}
        r = _ok(1000.0 + 2 * i)
        r.tcp_ms, r.under_load = ms, under
        rounds.append(r)
    return rounds


def test_load_comparison_finding_when_connections_fail_under_load():
    rounds = _rounds_with_load(lambda i: True, lambda i: i % 10 == 0)
    res = lw.build_result(rounds, duration_s=80,
                          load=lb.BurstResult(start_ts=1030.0, seconds=20.0, bytes=5_000_000, mbps=2.0))
    found = lwf.watch_findings(res)
    f = next(x for x in found if x.category == lw.CAT_LOAD)
    assert "33%" in f.detail and "3%" in f.detail          # lost-SYN under load vs idle
    assert "2.0 Mbit/s" in f.detail


def test_no_load_finding_when_load_makes_no_difference():
    rounds = _rounds_with_load(lambda i: i % 10 == 0, lambda i: i % 10 == 0)
    res = lw.build_result(rounds, duration_s=80,
                          load=lb.BurstResult(start_ts=1030.0, seconds=20.0, bytes=50_000_000, mbps=20.0))
    assert lw.CAT_LOAD not in [x.category for x in lwf.watch_findings(res)]


def test_timeline_reports_the_load_test():
    from modules import layer_watch_findings as f
    rounds = _rounds_with_load(lambda i: True, lambda i: False)
    res = lw.build_result(rounds, duration_s=80,
                          load=lb.BurstResult(start_ts=1030.0, seconds=20.0, bytes=5_000_000, mbps=2.0))
    line = next(x for x in f.format_timeline(res).splitlines() if x.startswith("Load test"))
    assert "2.0 Mbit/s" in line and "5.0 MB" in line and "lost-SYN 33% under load vs 0% idle" in line


def test_load_category_is_a_watch_category():
    assert lw.CAT_LOAD in lw.WATCH_CATEGORIES


# ── Worker and page wiring ───────────────────────────────────────────────────

def test_worker_passes_a_load_fn_only_when_asked(monkeypatch):
    from workers.diagnosis_worker import DiagnosisWorker
    from tests.test_diagnosis_worker import _cleanup, _run_body_collect, _stub_heavy_steps
    _stub_heavy_steps(monkeypatch)
    seen = []
    monkeypatch.setattr(lw, "run_watch",
                        lambda **kw: seen.append(kw.get("load_fn")) or lw.build_result([], duration_s=1))
    for flag in (False, True):
        w = DiagnosisWorker(symptom="dropping", load_test=flag)
        _run_body_collect(w)
        _cleanup(w)
    assert seen[0] is None and callable(seen[1])


def test_worker_load_fn_runs_the_capped_burst(monkeypatch):
    from workers.diagnosis_worker import DiagnosisWorker
    calls = {}
    monkeypatch.setattr(lb, "run_burst", lambda duration_s, **kw: calls.update(kw, d=duration_s)
                        or lb.BurstResult(start_ts=0))
    w = DiagnosisWorker(symptom="dropping", load_test=True)
    stop = threading.Event()
    w._load_fn()(stop, 15.0)
    assert calls["d"] == 15.0 and calls["stop_event"] is stop
    w.deleteLater()


@pytest.fixture
def page(qt_app):
    from PyQt6.QtWidgets import QApplication
    from ui.pages.diagnosis_page import DiagnosisPage
    p = DiagnosisPage()
    yield p
    p.deleteLater()
    for _ in range(3):
        QApplication.instance().processEvents()


def test_load_checkbox_shows_for_watching_symptoms_and_states_the_data_cap(page):
    page.preset_symptom("noconn")
    assert page._load_check.isHidden()
    page.preset_symptom("dropping")
    assert not page._load_check.isHidden()
    assert not page._load_check.isChecked()                 # opt-in
    assert "50 MB" in page._load_check.text()
    page.preset_symptom("slow")
    assert not page._load_check.isHidden()


def test_ladder_shows_the_load_test_while_it_runs(qt_app):
    from ui.widgets.connection_ladder import ConnectionLadder
    lad = ConnectionLadder()
    u = lw.WatchUpdate(round=_ok(0.0), layer=lw.LAYER_HEALTHY, untestable=frozenset(),
                       elapsed_s=30, total_s=120, drops=0, lost_syn_pct=None, last_drop=None,
                       context={}, load_active=True)
    lad.update_round(u)
    assert not lad._load.isHidden() and "load" in lad._load.text().lower()
    u.load_active = False
    lad.update_round(u)
    assert "finished" in lad._load.text().lower()
    lad.deleteLater()
