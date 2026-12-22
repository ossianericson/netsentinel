"""Internet Down (trust work, session E2): one alert when the internet connection stops
working, one when it is back, and silence when the outage is something else.

Known outage -> known alerts, played through the real monitor, payload and engine, wired by
app.py's own functions. Only the ping, the clock and the web check are faked.
"""
from __future__ import annotations

import time
from types import SimpleNamespace as NS

import pytest

QtWidgets = pytest.importorskip("PyQt6.QtWidgets")
_APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

import modules.availability_monitor as am  # noqa: E402
from modules import probe_reachability as pr  # noqa: E402
from modules.alert_engine import AlertEngine  # noqa: E402
from modules.alert_engine_internet import INTERNET_KEY  # noqa: E402
from modules.alert_suppressor import default_enabled, network_equipment_ids  # noqa: E402
from modules.alert_types import (  # noqa: E402
    CLASS_INTERRUPT_RULE_TYPES, INCIDENT_RULE_TYPES, INTERRUPT_RULE_TYPES, needs_attention,
)
from modules.metric_store import MetricStore  # noqa: E402
from modules.notification_router import NotificationRouter, ToastChannel  # noqa: E402
from modules.scan_persistence import persist_alert  # noqa: E402

GW, TV = "192.168.1.1", "192.168.1.20"
NET = ["8.8.8.8", "1.1.1.1"]


class _Home:
    """A home with a router, a TV and two internet test addresses; one cycle a minute."""

    def __init__(self, tmp_path, monkeypatch, *, v2=True, answered_before=True):
        import app
        self.store = MetricStore(db_path=tmp_path / "home.db")
        self.now = self.t0 = int(time.time()) - 5 * 3600
        self.up = {GW: True, TV: True, NET[0]: True, NET[1]: True}
        self.web = None           # None = the web check works exactly when the internet does
        self.link = True
        self.gateway_known = True
        self.watch_lan = True
        self.fired: list = []
        self.toasts: list = []
        self._app, self._v2, self._answered = app, v2, answered_before
        monkeypatch.setattr(am, "_ping", self._ping)
        monkeypatch.setattr(am, "_ping_jitter", lambda h, *a, **k: (self._ping(h), 1.0))
        monkeypatch.setattr("modules.network_logger._ping_once", self._ping)
        monkeypatch.setattr(am, "time", NS(time=lambda: self.now))
        monkeypatch.setattr("modules.utils_net.get_network_info",
                            lambda *a, **k: {"gateway": GW if self.gateway_known else None})
        monkeypatch.setattr("modules.layer_watch_probes._web_check", lambda *a, **k: self._web())
        monkeypatch.setattr(pr.socket, "getaddrinfo", lambda *a, **k: [("cached",)])
        monkeypatch.setattr("modules.probe_settings._path", lambda: tmp_path / "probe.json")
        self.start_app()

    def _ping(self, host, *_a, **_k):
        return 5.0 if self.link and self.up[host] else -1.0

    def _web(self):
        works = any(self.up[h] for h in NET) if self.web is None else self.web
        return self.link and works

    def start_app(self):
        self.engine = AlertEngine(store=self.store)
        rules = self.engine.get_rules()
        for r in rules:
            r.enabled = default_enabled(r.name)
        self.engine.set_rules(rules)
        self.engine.load_open_incidents(self.store.get_open_incidents(INCIDENT_RULE_TYPES))
        router = NotificationRouter()
        router.set_channels([ToastChannel(enabled=True)])
        router.set_toast_callback(self.toasts.append)
        router.set_class_delivery(True)
        self.engine.set_on_alert(router.dispatch)
        self.engine.set_alert_scope_checker(self.store.is_device_alert_in_scope)
        baselines = self._app._wire_signal_quality(self.engine, self.store, self._v2)
        self.engine.set_watch_scope(self.store.is_device_watched,
                                    lambda: network_equipment_ids({"gateway": GW}, None))
        self.engine.set_class_model(True)
        self.engine.set_outage_confirmation(2)
        self.engine.set_answer_history(lambda h: self._answered)
        worker = self._app._internet_availability_worker(self.store, baselines)
        self.net = worker._monitor
        worker.deleteLater()               # RULE-WIN4: never started, still needs releasing
        self.net._lan_check = lambda hosts: self.link
        self.lan = am.AvailabilityMonitor(
            self.store, targets=[am.TargetConfig(GW), am.TargetConfig(TV)],
            confirm_down=baselines is not None, lan_check=lambda hosts: self.link)

    def minutes(self, n, *, step=60, **changes):
        for name, value in changes.items():
            if name == "internet":
                self.up.update(dict.fromkeys(NET, value))
            elif name == "router":
                self.up.update({GW: value} | dict.fromkeys(NET, value))
            elif name == "link":
                self.link = value
        for _ in range(n):
            self.now += step
            for monitor in ([self.net, self.lan] if self.watch_lan else [self.net]):
                payload = am.cycle_payload(monitor.run_cycle())
                fired = (self.engine.evaluate_cycle(payload)
                         + self.engine.evaluate_internet_checks(payload))
                for a in fired:
                    persist_alert(self.store, a)
                    self.fired.append(((self.now - self.t0) // 60, a))

    def brief(self):
        return [(m, a.rule_type, a.is_resolution) for m, a in self.fired]


@pytest.fixture(params=[True, False], ids=["v2-on", "v2-off"])
def home(request, tmp_path, monkeypatch):
    return _Home(tmp_path, monkeypatch, v2=request.param)


# ── The outage itself ─────────────────────────────────────────────────────────

def test_one_alert_when_the_internet_goes_down_and_one_when_it_is_back(home):
    home.minutes(3)
    home.minutes(30, internet=False)
    home.minutes(5, internet=True)
    assert home.brief() == [(5, "INTERNET_DOWN", False), (34, "INTERNET_DOWN", True)]
    down, back = (a for _m, a in home.fired)
    assert down.severity == "CRITICAL" and down.host == INTERNET_KEY
    assert "Your internet connection is down. Your router answers" in down.message
    assert "between your router and your provider" in down.message
    assert back.message == "Your internet connection is back after 30 min."
    assert back.downtime_s == 30 * 60
    assert [t.rule_type for t in home.toasts] == ["INTERNET_DOWN"] * 2


def test_one_failed_check_is_not_an_outage(home):
    home.minutes(3)
    home.minutes(1, internet=False)
    home.minutes(3, internet=True)
    assert home.fired == []


def test_one_test_address_down_is_not_an_outage(home):
    home.minutes(2)
    home.up[NET[0]] = False
    home.minutes(10)
    assert home.fired == []


def test_the_alert_is_an_open_problem_until_the_internet_is_back(home):
    home.minutes(2)
    home.minutes(5, internet=False)
    rows = home.store.get_alert_history(hours=24)
    assert [r["rule_type"] for r in rows if needs_attention(r, now=home.now)] == ["INTERNET_DOWN"]
    home.minutes(2, internet=True)
    rows = home.store.get_alert_history(hours=24)
    assert [r for r in rows if needs_attention(r, now=home.now)] == []


def test_a_connection_that_comes_and_goes_is_not_a_stream_of_alerts(home):
    home.minutes(3)
    for _ in range(5):                 # 25 minutes: three down, two up
        home.minutes(3, internet=False)
        home.minutes(2, internet=True)
    downs = [m for m, a in home.fired if not a.is_resolution]
    assert len(downs) <= 3 and all(b - a >= 10 for a, b in zip(downs, downs[1:]))


# ── Not an outage of the internet ─────────────────────────────────────────────

def test_a_router_that_goes_down_is_one_router_alert_not_two(home):
    home.minutes(3)
    home.minutes(3, router=False)
    home.up[GW] = True                 # the router is up again, not yet the line behind it
    home.minutes(3)
    home.minutes(5, internet=True)
    assert home.brief() == [(5, "HOST_DOWN", False), (7, "HOST_DOWN", True)]
    assert home.fired[0][1].host == GW


def test_no_internet_long_after_the_router_came_back_is_reported(home):
    home.minutes(3)
    home.minutes(3, router=False)
    home.up[GW] = True
    home.minutes(12)
    assert [a.rule_type for _m, a in home.fired] == ["HOST_DOWN", "HOST_DOWN", "INTERNET_DOWN"]


def test_this_pc_off_its_network_is_silent(home):
    home.minutes(3)
    home.minutes(10, link=False)
    home.minutes(3, link=True)
    assert home.fired == []


def test_blocked_test_addresses_are_not_an_outage(home):
    """A work network that blocks ping to 8.8.8.8 and 1.1.1.1 while websites load."""
    home.minutes(2)
    home.web = True
    home.minutes(10, internet=False)
    assert home.fired == []


def test_addresses_that_never_answered_did_not_go_down(tmp_path, monkeypatch):
    home = _Home(tmp_path, monkeypatch, answered_before=False)
    home.minutes(10, internet=False)
    assert home.fired == []


# ── The router cannot speak for itself ────────────────────────────────────────

def test_a_dead_router_nobody_watches_is_still_reported(home):
    """Before the first scan no monitor checks the router, so Host Down cannot report it."""
    home.watch_lan = False
    home.minutes(3)
    home.minutes(5, router=False)
    assert home.brief() == [(5, "INTERNET_DOWN", False)]
    assert "Your router does not answer this PC either" in home.fired[0][1].message


def test_a_dead_router_with_host_down_switched_off_is_still_reported(home):
    for r in home.engine._rules:
        r.enabled = r.enabled and r.rule_type != "HOST_DOWN"
    home.minutes(3)
    home.minutes(5, router=False)
    assert home.brief() == [(5, "INTERNET_DOWN", False)]


def test_an_unknown_router_does_not_hide_the_outage(home):
    home.gateway_known = False
    home.minutes(3)
    home.minutes(5, internet=False)
    assert home.brief() == [(5, "INTERNET_DOWN", False)]
    assert "1.1.1.1, 8.8.8.8" in home.fired[0][1].message


# ── Restart, sleep, switches ──────────────────────────────────────────────────

def test_a_restart_during_the_outage_is_not_a_second_alert(home):
    home.minutes(3)
    home.minutes(5, internet=False)
    home.start_app()
    home.minutes(20)
    home.minutes(2, internet=True)
    assert [r for _m, _t, r in home.brief()] == [False, True]
    assert home.fired[1][1].message == "Your internet connection is back."   # closed in between


def test_sleep_is_not_the_second_failed_check(home):
    home.minutes(3)
    home.minutes(1, internet=False)
    home.minutes(1, step=8 * 3600)     # asleep all night, the Wi-Fi not yet working
    home.minutes(3, internet=True)
    assert home.fired == []


def test_a_night_asleep_does_not_lengthen_the_outage(home):
    home.minutes(3)
    home.minutes(5, internet=False)
    home.minutes(1, step=8 * 3600)
    home.minutes(1, internet=True)
    assert home.fired[-1][1].message == "Your internet connection is back."
    assert home.fired[-1][1].downtime_s is None


def test_switched_off_is_silent(home):
    for r in home.engine._rules:
        r.enabled = r.enabled and r.rule_type != "INTERNET_DOWN"
    home.minutes(3)
    home.minutes(5, internet=False)
    home.minutes(3, internet=True)
    assert home.fired == []


# ── On by default, for new and existing profiles, and visible ─────────────────

def test_the_rule_is_on_by_default_and_may_interrupt():
    rule = next(r for r in AlertEngine().get_rules() if r.rule_type == "INTERNET_DOWN")
    assert default_enabled(rule.name)
    for group in (INCIDENT_RULE_TYPES, INTERRUPT_RULE_TYPES, CLASS_INTERRUPT_RULE_TYPES):
        assert "INTERNET_DOWN" in group


def test_the_rule_is_listed_first_on_the_notifications_page():
    from ui.pages.notif_channel_panels import _ALERT_RULE_DEFS
    assert _ALERT_RULE_DEFS[0][:2] == ("Internet Down", "INTERNET_DOWN")


def test_the_fix_this_button_opens_the_diagnosis(home):
    home.minutes(2)
    home.minutes(3, internet=False)
    assert home.fired[0][1].cta_page == "What's Wrong?"


# ── The router check ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("replies, expected", [
    ([5.0], True), ([-1.0, -1.0, 4.0], True), ([-1.0, -1.0, -1.0], False)])
def test_router_answers_needs_more_than_one_lost_ping(monkeypatch, replies, expected):
    left = iter(replies)
    monkeypatch.setattr("modules.network_logger._ping_once", lambda h: next(left))
    monkeypatch.setattr("modules.utils_net.get_network_info", lambda: {"gateway": GW})
    assert pr.router_answers() == (GW, expected)


def test_router_answers_without_a_gateway_is_unknown(monkeypatch):
    monkeypatch.setattr("modules.utils_net.get_network_info", lambda: {"gateway": None})
    assert pr.router_answers() == ("", None)


def test_a_failing_router_check_is_unknown(tmp_path, monkeypatch):
    def boom():
        raise OSError("no")
    monkeypatch.setattr(am, "_ping", lambda h: -1.0)
    r = am.AvailabilityMonitor(MetricStore(db_path=tmp_path / "m.db"),
                               targets=[am.TargetConfig(NET[0])], router_fn=boom).run_cycle()
    assert (r.internet, r.router, r.router_answers) == (True, "", None)
