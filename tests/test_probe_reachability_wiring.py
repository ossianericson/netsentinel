"""B2 wiring (Probe Targets audit 2026-12-11): app.py feeds the always-on availability
worker's cycles into ProbeReachabilityWatch, and a Probe Targets save forgets them.

experimental/probe_reachability_hint (RULE-EXP1, default on) decides whether the
availability monitor collects internet evidence at all; with it off nothing changes.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

QtCore = pytest.importorskip("PyQt6.QtCore")
QtWidgets = pytest.importorskip("PyQt6.QtWidgets")

import app  # noqa: E402
from modules import probe_reachability as pr  # noqa: E402
from modules.app_health import AppHealth  # noqa: E402
from modules.app_health_catalogue import PROBE_TARGET_UNREACHABLE  # noqa: E402


def _flush():
    for _ in range(3):
        QtWidgets.QApplication.instance().processEvents()


@pytest.fixture
def flag():
    qs = QtCore.QSettings("NetSentinel", "NetSentinel")

    def set_flag(value):
        qs.setValue(pr.FLAG_KEY, value)
        qs.sync()

    yield set_flag
    qs.remove(pr.FLAG_KEY)
    qs.sync()


@pytest.fixture
def worker_factory(tmp_path, monkeypatch):
    monkeypatch.setattr("modules.app_paths.get_app_data_dir", lambda: tmp_path)
    made = []

    def build():
        made.append(app._internet_availability_worker(MagicMock(), None))
        return made[-1]

    yield build
    for w in made:
        w.deleteLater()  # RULE-WIN4: a never-started QThread still needs releasing
    _flush()


def test_flag_on_by_default_gives_the_monitor_internet_evidence(flag, worker_factory):
    assert worker_factory()._monitor._evidence_fn is pr.internet_evidence


def test_only_the_internet_monitor_asks_about_the_router(worker_factory):
    assert worker_factory()._monitor._router_fn is pr.router_answers


def test_flag_off_leaves_the_monitor_without_evidence(flag, worker_factory):
    flag(False)
    assert worker_factory()._monitor._evidence_fn is None


class _Changed(QtCore.QObject):
    probe_settings_changed = QtCore.pyqtSignal(object)


class _Worker(QtCore.QObject):
    cycle_done = QtCore.pyqtSignal(dict)


def _blocked_cycle(ts):
    return {"ts": ts, "states": {}, "rtts": {"8.8.8.8": -1.0, "1.1.1.1": -1.0},
            "evidence": [pr.EVIDENCE_HTTP]}


def test_three_blocked_cycles_raise_the_condition_and_a_save_clears_it(flag):
    health = AppHealth()
    page, worker = _Changed(), _Worker()
    window = SimpleNamespace(_settings_page=page)
    try:
        app._wire_probe_reachability(window, health, worker)
        for ts in (60, 120, 180):
            worker.cycle_done.emit(_blocked_cycle(ts))
        cond = health.get(PROBE_TARGET_UNREACHABLE.key)
        assert cond is not None and "8.8.8.8" in cond.what

        page.probe_settings_changed.emit(object())
        cond = health.get(PROBE_TARGET_UNREACHABLE.key)
        assert cond is None or cond.resolved_at is not None
    finally:
        page.deleteLater()
        worker.deleteLater()
        _flush()


def test_flag_off_wires_no_watch(flag):
    flag(False)
    health = AppHealth()
    page, worker = _Changed(), _Worker()
    window = SimpleNamespace(_settings_page=page)
    try:
        app._wire_probe_reachability(window, health, worker)
        for ts in (60, 120, 180):
            worker.cycle_done.emit(_blocked_cycle(ts))
        assert health.get(PROBE_TARGET_UNREACHABLE.key) is None
    finally:
        page.deleteLater()
        worker.deleteLater()
        _flush()


# ── The flag reaches every caller of the hint ────────────────────────────────

class _Captured(Exception):
    """Stops the caller right after the captured call."""


@pytest.mark.parametrize("on", [True, False])
def test_root_cause_page_passes_the_flag_to_correlate(flag, monkeypatch, on):
    from modules import root_cause_correlator as rcc
    from ui.tabs_analysis import _AnalysisTabsMixin

    flag(on)
    seen = {}

    def fake_correlate(**kw):
        seen.update(kw)
        raise _Captured

    monkeypatch.setattr(rcc, "correlate", fake_correlate)
    status = QtWidgets.QLabel()
    host = SimpleNamespace(_diag_result=None, _m3_result=object(), _m1_result=None, _m2_result=None,
                           _net_info={}, _logger_worker=None, _corr_status=status)
    try:
        _AnalysisTabsMixin._run_correlator(host)
        assert seen["reachability_hint"] is on
    finally:
        status.deleteLater()
        _flush()


@pytest.mark.parametrize("on", [True, False])
def test_diagnosis_passes_the_flag_to_the_watch_and_the_correlator(flag, monkeypatch, on):
    from modules import layer_watch as lw
    from modules import root_cause_correlator as rcc
    from tests.test_diagnosis_worker import _stub_heavy_steps
    from workers.diagnosis_worker import DiagnosisWorker

    flag(on)
    _stub_heavy_steps(monkeypatch)
    seen = {}

    def fake_watch(**kw):
        seen["watch"] = kw.get("reachability_hint")
        return lw.build_result([], duration_s=kw.get("duration_s", 0))

    real_correlate = rcc.correlate

    def spy_correlate(**kw):
        seen["correlate"] = kw.get("reachability_hint")
        return real_correlate(**kw)

    monkeypatch.setattr(lw, "run_watch", fake_watch)
    monkeypatch.setattr(rcc, "correlate", spy_correlate)
    w = DiagnosisWorker(symptom="dropping")
    try:
        w._run_body()
        assert seen == {"watch": on, "correlate": on}
    finally:
        w.deleteLater()
        _flush()


@pytest.mark.parametrize("on", [True, False])
def test_network_logger_gets_evidence_only_with_the_flag(flag, monkeypatch, on):
    import threading

    from modules import network_logger
    from workers.scan_worker import LoggerWorker

    flag(on)
    made = {}

    class _FakeLogger:
        def __init__(self, **kw):
            made.update(kw)
            self._stop_event = threading.Event()
            self._stop_event.set()
            self.log_file = SimpleNamespace(name="log.csv")

        def start(self, **_kw):
            pass  # the fake never probes

        def wait(self):
            return self._stop_event.is_set()

    monkeypatch.setattr(network_logger, "NetworkLogger", _FakeLogger)
    w = LoggerWorker()
    try:
        w.run()
        assert made["evidence_fn"] is (pr.internet_evidence if on else None)
    finally:
        w.deleteLater()
        _flush()
