"""Tests for modules/storm_analyser.py — broadcast storm analyser."""
import pytest

from modules.storm_analyser import StormResult, THRESHOLD_WARNING, BROADCAST_MAC, scan
from tests._frames import DeadCapture, feed


@pytest.fixture
def no_capture(monkeypatch):
    """No driver, or no right to listen: the capture ends before it begins."""
    monkeypatch.setattr("modules.storm_analyser.Capture", DeadCapture)
    monkeypatch.setattr("time.sleep", lambda _s: None)


def test_import():
    assert callable(scan)
    assert StormResult is not None
    assert BROADCAST_MAC == "ff:ff:ff:ff:ff:ff"


def test_threshold_is_positive():
    assert THRESHOLD_WARNING > 0


def test_broadcast_mac_constant():
    assert BROADCAST_MAC == "ff:ff:ff:ff:ff:ff"


def test_storm_result_defaults():
    r = StormResult()
    assert r.storm_level in ("CLEAN", "WARNING", "STORM", "UNKNOWN")
    assert r.total_broadcast == 0
    assert r.bcast_per_sec == 0.0
    assert r.top_sources == []


def test_storm_result_custom():
    r = StormResult(storm_level="STORM", bcast_per_sec=5000.0)
    assert r.storm_level == "STORM"
    assert r.bcast_per_sec == 5000.0


def test_scan_without_a_capture_returns_result(no_capture):
    result = scan(duration=1)
    assert isinstance(result, StormResult)
    assert result.storm_level == "UNKNOWN"


# ── Threshold / classification-logic tests ───────────────────────────────────

def test_threshold_storm_greater_than_warning():
    from modules.storm_analyser import THRESHOLD_STORM
    assert THRESHOLD_STORM > THRESHOLD_WARNING


def test_clean_level_is_below_warning_threshold():
    r = StormResult(bcast_per_sec=float(THRESHOLD_WARNING - 1), storm_level="CLEAN")
    assert r.storm_level == "CLEAN"
    assert r.bcast_per_sec < THRESHOLD_WARNING


def test_warning_level_is_between_thresholds():
    from modules.storm_analyser import THRESHOLD_STORM
    mid = (THRESHOLD_WARNING + THRESHOLD_STORM) / 2
    r = StormResult(bcast_per_sec=mid, storm_level="WARNING")
    assert r.storm_level == "WARNING"
    assert r.bcast_per_sec >= THRESHOLD_WARNING
    assert r.bcast_per_sec < THRESHOLD_STORM


def test_storm_level_is_at_or_above_storm_threshold():
    from modules.storm_analyser import THRESHOLD_STORM
    r = StormResult(bcast_per_sec=float(THRESHOLD_STORM), storm_level="STORM")
    assert r.storm_level == "STORM"
    assert r.bcast_per_sec >= THRESHOLD_STORM


def test_storm_result_rogue_matches_list():
    r = StormResult(rogue_matches=["aa:bb:cc:dd:ee:ff"])
    assert "aa:bb:cc:dd:ee:ff" in r.rogue_matches


def test_storm_result_top_sources_ordering():
    sources = [("aa:bb:cc:00:00:01", 500), ("aa:bb:cc:00:00:02", 200)]
    r = StormResult(top_sources=sources)
    assert r.top_sources[0][1] > r.top_sources[1][1]


def test_scan_without_a_capture_calls_on_error(no_capture):
    errors = []
    result = scan(duration=1, on_error=errors.append)
    assert result.storm_level == "UNKNOWN"
    assert len(errors) == 1
    assert "no capture rights" in errors[0]


def test_scan_without_a_capture_does_not_count_down(no_capture):
    calls = []
    scan(duration=5, progress_cb=calls.append)
    assert calls == [], "there is nothing to wait for"


def test_scan_result_has_plain_verdict_without_a_capture(no_capture):
    result = scan(duration=1)
    assert isinstance(result.plain_verdict, str)
    assert len(result.plain_verdict) > 0


# ── stop_event cooperative cancellation (finding #16) ────────────────────────

def test_scan_stops_early_when_stop_event_already_set(monkeypatch):
    """scan() must check stop_event each second and stop the sniffer early,
    mirroring the existing pattern in modules/stp_detector.py.

    Without this, Module3Worker has no way to end the child process's blocking
    sniff loop cooperatively, so an app-close during a storm scan force-kills
    the QThread and orphans the multiprocessing.Process (finding #16)."""
    import threading
    from modules import storm_analyser as m

    class _FakeSniffer:
        missed = 0

        def __init__(self):
            self.stopped = False

        def start(self):
            pass

        def stop(self):
            self.stopped = True

    fake_sniffer = _FakeSniffer()
    monkeypatch.setattr(m, "Capture", lambda *_what: fake_sniffer)
    monkeypatch.setattr(m.time, "sleep", lambda _s: None)

    stop_event = threading.Event()
    stop_event.set()  # already cancelled before scan() even starts waiting

    calls = []
    m.scan(duration=30, progress_cb=calls.append, stop_event=stop_event)

    assert fake_sniffer.stopped is True
    assert any("cancel" in c.lower() for c in calls), calls


# ── Frames that came too fast ─────────────────────────────────────────────────

def test_what_was_too_fast_to_count_is_said(monkeypatch):
    """A quiet number is no all-clear when the PC could not keep up (RULE-SURF1)."""
    frame = b"\xff" * 6 + bytes.fromhex("0200000000aa") + b"\x08\x06" + bytes(46)
    monkeypatch.setattr("time.sleep", lambda _s: None)
    monkeypatch.setattr("modules.storm_analyser.Capture", feed(frame, missed=12_345))
    result = scan(duration=1)
    assert result.missed == 12_345 and "12,345 more frames came too fast" in result.plain_verdict
    monkeypatch.setattr("modules.storm_analyser.Capture", feed(frame))
    assert "too fast" not in scan(duration=1).plain_verdict
