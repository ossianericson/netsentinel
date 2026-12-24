"""signal_quality_v2 on by default (trust work, session E2).

The path the owner uses daily becomes the one a new user gets. It must not lose an alert the
old path gave: known outage -> the same alerts with the setting on, off and never touched.
"""
from __future__ import annotations

import time
from types import SimpleNamespace as NS

import pytest

import app
import modules.availability_monitor as am
from modules.alert_engine import AlertEngine
from modules.alert_suppressor import default_enabled
from modules.metric_store import MetricStore

GW = "192.168.1.1"
U, D = True, False


class _Settings(dict):
    """QSettings as app.py reads it."""
    def value(self, key, default=None, type=None):
        return self.get(key, default)


KEY = "experimental/signal_quality_v2"


@pytest.mark.parametrize("profile, expected", [
    ({}, True), ({KEY: True}, True), ({KEY: False}, False)],
    ids=["fresh", "on", "switched off"])
def test_on_by_default_and_the_off_switch_works(profile, expected, tmp_path):
    on = app._signal_quality_v2_on(_Settings(profile))
    assert on is expected
    engine = AlertEngine()
    store = MetricStore(db_path=tmp_path / "p.db")
    baselines = app._wire_signal_quality(engine, store, on)
    assert (baselines is not None) is expected
    assert (engine._availability_gate is not None) is expected
    worker = app._internet_availability_worker(store, baselines)
    assert (worker._monitor._down_gate is not None) is expected
    worker.deleteLater()


class _Lan:
    def __init__(self, tmp_path, monkeypatch, on):
        self.store = MetricStore(db_path=tmp_path / "lan.db")
        self.now = self.t0 = int(time.time()) - 5 * 3600
        self.engine = AlertEngine(store=self.store)
        rules = self.engine.get_rules()
        for r in rules:
            r.enabled = default_enabled(r.name)
        self.engine.set_rules(rules)
        baselines = app._wire_signal_quality(self.engine, self.store, on)
        self.watched = {GW}
        self.engine.set_watch_scope(lambda h: h in self.watched)
        self.engine.set_class_model(True)
        self.engine.set_outage_confirmation(2)
        self.engine.set_answer_history(lambda h: True)
        self.monitor = am.AvailabilityMonitor(
            self.store, targets=[am.TargetConfig(GW), am.TargetConfig("192.168.1.50")],
            confirm_down=baselines is not None)
        self.reply = {}
        monkeypatch.setattr(am, "_ping", lambda h: 5.0 if self.reply.get(h, True) else -1.0)
        monkeypatch.setattr(am, "time", NS(time=lambda: self.now))
        self.fired = []

    def play(self, pattern):
        for up in pattern:
            self.now += 60
            self.reply[GW] = up
            for a in self.engine.evaluate_cycle(am.cycle_payload(self.monitor.run_cycle())):
                self.fired.append(((self.now - self.t0) // 60, a.rule_type, a.is_resolution))
        return self.fired


@pytest.fixture(params=[True, False], ids=["on", "off"])
def lan(request, tmp_path, monkeypatch):
    return _Lan(tmp_path, monkeypatch, request.param)


def test_a_router_that_goes_down_alerts_at_the_second_failed_check(lan):
    assert lan.play([U, U, D, D, D, D, U]) == [(4, "HOST_DOWN", False), (7, "HOST_DOWN", True)]


def test_one_lost_ping_is_no_alert(lan):
    assert lan.play([U, U, D, U, U, D, U]) == []


def test_one_lost_ping_at_the_very_first_check_is_no_alert(lan):
    assert lan.play([D, U, U]) == []


def test_down_from_the_first_check_is_reported(lan):
    assert lan.play([D, D, D]) == [(2, "HOST_DOWN", False)]


def test_losing_every_other_ping_is_reported(lan):
    assert ("FLAP", False) in [(t, r) for _m, t, r in lan.play([U, D] * 10)]


def test_a_router_that_flaps_and_then_dies_is_reported_as_down(lan):
    """The one check the edge gate admits fell in the flapping episode, so it never spoke again."""
    fired = lan.play([U, U, D, D] * 5 + [D] * 20)
    assert ("HOST_DOWN", False) in [(t, r) for _m, t, r in fired][-1:]


def test_still_down_when_a_maintenance_window_ends_is_reported(lan):
    window = ["Router update"]
    lan.engine.set_maintenance_checker(lambda h: window[0])
    lan.play([U, D, D, D, D])
    assert lan.fired == []
    window[0] = None
    assert lan.play([D, D, D]) == [(6, "HOST_DOWN", False)]


def test_down_while_the_app_was_starting_is_reported_afterwards(lan):
    lan.engine.set_warmup_period(1000)
    lan.play([D, D, D])
    assert lan.fired == []
    lan.engine.set_warmup_period(0)
    assert lan.play([D, D]) == [(4, "HOST_DOWN", False)]


def test_an_outage_of_two_days_is_one_alert_and_a_daily_reminder(lan):
    downs = [m for m, t, r in lan.play([U] + [D] * (2 * 1440 + 30)) if t == "HOST_DOWN"]
    assert len(downs) == 3 and downs[1] - downs[0] >= 1440


def test_marking_a_device_that_is_already_down_does_not_announce_it(tmp_path, monkeypatch):
    lan = _Lan(tmp_path, monkeypatch, True)
    lan.watched.clear()
    lan.play([U, D, D, D])
    lan.watched.add(GW)
    assert lan.play([D, D, D]) == []


def test_app_feeds_every_cycle_to_the_internet_check():
    """_on_cycle is a closure inside main()'s wiring, so its source is what can be checked."""
    import ast
    import inspect
    calls = {n.func.attr for fn in ast.walk(ast.parse(inspect.getsource(app)))
             if isinstance(fn, ast.FunctionDef) and fn.name == "_on_cycle"
             for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert {"evaluate_cycle", "evaluate_internet_checks"} <= calls
