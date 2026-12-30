"""Golden tests from Phase F3 (session 26): a week of normal life in a simulated home, then one
real fault of each kind. Each test here failed on the code before the session."""
from __future__ import annotations

import time

import pytest
from PyQt6.QtCore import QSettings


@pytest.fixture
def ini(tmp_path, monkeypatch):
    """A QSettings of our own, so nothing reads or writes the user's."""
    path = str(tmp_path / "settings.ini")
    monkeypatch.setattr("PyQt6.QtCore.QSettings",
                        lambda *_a: QSettings(path, QSettings.Format.IniFormat))
    return lambda: QSettings(path, QSettings.Format.IniFormat)


def test_a_scheduled_check_delivers_its_result_and_remembers_the_time(qt_app, ini):
    """The run memory raised "name 'QSettings' is not defined": every nightly port sweep, CVE
    re-check, exposure check and scheduled speed test ran, and its result was thrown away."""
    import app
    from workers.proactive_probe_worker import ProactiveProbeWorker

    results, errors = [], []
    worker = ProactiveProbeWorker(probe=lambda: "report", interval_s=86400)
    worker.probe_done.connect(results.append)
    worker.error.connect(errors.append)
    app._keep_schedule_across_restarts("port_sweep", worker)
    worker._wait = lambda seconds: setattr(worker, "_running", seconds <= 0)   # one round
    worker.run()

    assert errors == []
    assert results == ["report"]
    assert abs(ini().value("schedule/port_sweep_last_run", 0.0, type=float) - time.time()) < 60
    assert worker._first_wait_s() > 86000      # and the next start of the app waits for its turn


# ── Sleeping phones and busy Wi-Fi ───────────────────────────────────────────

_NAS, _PHONE = "192.168.68.20", "192.168.68.101"


class _Home:
    """The real monitor and the real engine, wired as in app.py, on scripted pings."""

    def __init__(self, tmp_path, monkeypatch, watched, handheld=()):
        import app
        import modules.availability_monitor as am
        from modules.alert_engine import AlertEngine
        from modules.alert_suppressor import default_enabled
        from modules.metric_store import MetricStore

        self.alerts, self.pings = [], {}
        self.now = 1_800_000_000
        monkeypatch.setattr(am.time, "time", lambda: self.now)
        monkeypatch.setattr(am, "_ping", self._ping)
        store = MetricStore(db_path=tmp_path / "home.db")
        self.engine = AlertEngine(store=store, on_alert=self.alerts.append)
        rules = self.engine.get_rules()
        for rule in rules:
            rule.enabled = default_enabled(rule.name)
        self.engine.set_rules(rules)
        baselines = app._wire_signal_quality(self.engine, store, True)
        self.engine.set_watch_scope(lambda host: host in watched, set)
        self.engine.set_class_model(True)
        self.engine.set_outage_confirmation(2)
        self.engine.set_handheld_checker(lambda host: host in handheld)
        self.monitor = am.AvailabilityMonitor(
            store, [am.TargetConfig(h) for h in (*watched, "192.168.68.1")],
            threshold_provider=baselines.degraded_threshold, confirm_down=True)

    def _ping(self, host, *_a):
        script = self.pings.get(host)
        return (script.pop(0) if script else 5.0) if isinstance(script, list) else (
            5.0 if script is None else script)

    def minutes(self, n, **_kw):
        import modules.availability_monitor as am
        for _ in range(n):
            self.engine.evaluate_cycle(am.cycle_payload(self.monitor.run_cycle()))
            self.now += 60

    def told(self):
        return [(a.rule_type, a.host, a.is_resolution) for a in self.alerts]


def test_a_sleeping_phone_did_not_go_offline(tmp_path, monkeypatch):
    """A watched phone that skipped pings for 8 minutes gave "went offline" and "is back" about
    34 times a day in the simulated home."""
    home = _Home(tmp_path, monkeypatch, {_PHONE}, handheld={_PHONE})
    home.minutes(5)
    for _ in range(3):
        home.pings[_PHONE] = -1.0
        home.minutes(8)
        home.pings[_PHONE] = None
        home.minutes(3)
    assert home.told() == []


def test_a_phone_that_leaves_is_told_once_with_the_real_time(tmp_path, monkeypatch):
    home = _Home(tmp_path, monkeypatch, {_PHONE}, handheld={_PHONE})
    home.minutes(5)
    home.pings[_PHONE] = -1.0
    home.minutes(60)
    home.pings[_PHONE] = None
    home.minutes(5)
    assert home.told() == [("HOST_DOWN", _PHONE, False), ("HOST_DOWN", _PHONE, True)]
    assert "1 h." in home.alerts[1].message      # from the first missed check, not the tenth


_ROUTER = "192.168.68.1"


def test_a_watched_phone_does_not_split_an_outage_of_everything(tmp_path, monkeypatch):
    """A phone needs ten checks, so for ten minutes "nothing answers" was not true: one message
    for each device, the phone's as the last, and as many when it was over."""
    home = _Home(tmp_path, monkeypatch, {_ROUTER, _NAS, _PHONE}, handheld={_PHONE})
    home.minutes(5)
    home.pings.update(dict.fromkeys((_ROUTER, _NAS, _PHONE), -1.0))
    home.minutes(15)
    assert home.told() == [("HOST_DOWN", "(network)", False)]
    assert "Nothing on your network answers" in home.alerts[0].message
    home.pings.clear()
    home.minutes(5)
    assert home.told()[1:] == [("HOST_DOWN", "(network)", True)]


def test_devices_that_follow_a_minute_later_belong_to_the_same_outage(tmp_path, monkeypatch):
    """Each batch replaced the group before it, whose devices then came back one message each."""
    import modules.availability_monitor as am
    hosts = [f"192.168.68.{n}" for n in range(40, 52)]
    home = _Home(tmp_path, monkeypatch, set(hosts))
    home.monitor.set_targets([am.TargetConfig(h) for h in (_ROUTER, *hosts)])
    home.minutes(5)
    home.pings.update(dict.fromkeys(hosts[:6], -1.0))
    home.minutes(1)
    home.pings.update(dict.fromkeys(hosts[6:], -1.0))
    home.minutes(9)
    home.pings = {hosts[0]: -1.0}
    home.minutes(5)
    assert home.told() == [("HOST_DOWN", "(network)", False), ("HOST_DOWN", "(network)", True)]
    assert f"Still offline: {hosts[0]}" in home.alerts[1].message


def test_a_device_that_fails_later_is_told_during_an_open_outage(tmp_path, monkeypatch):
    """Kept loud: only what went down together is one outage."""
    import modules.availability_monitor as am
    hosts = [f"192.168.68.{n}" for n in range(40, 46)]
    home = _Home(tmp_path, monkeypatch, {_NAS, *hosts})
    home.monitor.set_targets([am.TargetConfig(h) for h in (_ROUTER, _NAS, *hosts)])
    home.minutes(5)
    home.pings.update(dict.fromkeys(hosts, -1.0))
    home.minutes(20)
    home.pings[_NAS] = -1.0
    home.minutes(5)
    assert home.told() == [("HOST_DOWN", "(network)", False), ("HOST_DOWN", _NAS, False)]


def test_ping_loss_twice_in_a_row_is_checked_before_it_is_an_outage(tmp_path, monkeypatch):
    home = _Home(tmp_path, monkeypatch, {_NAS})
    home.minutes(5)
    home.pings[_NAS] = [-1.0, -1.0, -1.0, 7.0]   # two checks lost; the second answer when asked again
    home.minutes(10)
    assert home.told() == []


def test_a_phone_in_deep_sleep_is_asked_again_at_every_check(tmp_path, monkeypatch):
    """Only the first missed checks were repeated: from then on one lost ping a minute was enough,
    and a phone that lay at home all night "went offline" at 03:37 (simulated week)."""
    import modules.availability_monitor as am
    home = _Home(tmp_path, monkeypatch, {_PHONE}, handheld={_PHONE})
    home.minutes(5)
    start, asked = home.now, []

    def dozing(host, *_a):
        """Minute 2: no answer at all. Every other minute: only the third ping is answered."""
        if host != _PHONE:
            return 5.0
        asked.append(home.now)
        return 90.0 if home.now != start + 60 and asked.count(home.now) == 3 else -1.0

    monkeypatch.setattr(am, "_ping", dozing)
    home.minutes(15)
    assert home.told() == []


def test_a_switch_that_fails_does_not_hold_up_the_round(tmp_path, monkeypatch):
    """Three more pings of 2 seconds for each device, one after the other: with 40 devices
    behind the switch that round took more than five minutes, and its alerts came as late."""
    import threading
    import modules.availability_monitor as am
    home = _Home(tmp_path, monkeypatch, {_NAS})
    hosts = [f"192.168.68.{n}" for n in range(30, 70)]
    home.monitor.set_targets([am.TargetConfig(h) for h in (_NAS, *hosts)])
    home.minutes(3)
    home.pings.update(dict.fromkeys((_NAS, *hosts), -1.0))
    home.minutes(1)
    lock, busy, most = threading.Lock(), [0], [0]

    def slow(host, *_a):
        with lock:
            busy[0] += 1
            most[0] = max(most[0], busy[0])
        threading.Event().wait(0.02)
        with lock:
            busy[0] -= 1
        return -1.0

    monkeypatch.setattr(am, "_ping", slow)
    home.minutes(1)
    assert most[0] >= 8, "the extra pings still wait for each other"
    assert home.told() == [("HOST_DOWN", _NAS, False)]


def test_a_device_that_is_off_for_long_gets_one_ping_a_minute(tmp_path, monkeypatch):
    """The extra pings are for a device that has just gone, not for one that is switched off."""
    import modules.availability_monitor as am
    home = _Home(tmp_path, monkeypatch, {_NAS})
    home.minutes(3)
    home.pings[_NAS] = -1.0
    home.minutes(30)
    asked: list = []
    monkeypatch.setattr(am, "_ping", lambda host, *_a: asked.append(host) or home._ping(host))
    home.minutes(10)
    assert asked.count(_NAS) == 10


def test_a_device_that_loses_power_is_told_after_two_checks(tmp_path, monkeypatch):
    home = _Home(tmp_path, monkeypatch, {_NAS})
    home.minutes(5)
    home.pings[_NAS] = -1.0
    home.minutes(1)
    assert home.told() == []
    home.minutes(1)
    assert home.told() == [("HOST_DOWN", _NAS, False)]
    home.minutes(1)
    home.pings[_NAS] = None
    home.minutes(3)
    assert home.told()[1:] == [("HOST_DOWN", _NAS, True)]
    assert "3 min." in home.alerts[1].message


def test_every_other_ping_lost_still_alerts(tmp_path, monkeypatch):
    """Kept loud on purpose (session 18): the new check must not hide a bad connection."""
    home = _Home(tmp_path, monkeypatch, {_NAS})
    home.minutes(5)
    home.pings[_NAS] = [-1.0, 5.0] * 15
    home.minutes(30)
    assert ("FLAP", _NAS, False) in home.told()


def test_the_store_knows_which_devices_sleep(tmp_path):
    from modules.metric_store import MetricStore
    store = MetricStore(db_path=tmp_path / "types.db")
    store.upsert_known_device(mac="f2:11:22:aa:01:01", ip=_PHONE, device_type="iPhone / iPad")
    store.upsert_known_device(mac="00:11:32:aa:00:20", ip=_NAS, device_type="File / NAS Server")
    assert store.is_device_handheld(_PHONE) and store.is_device_handheld("f2:11:22:aa:01:01")
    assert not store.is_device_handheld(_NAS) and not store.is_device_handheld("192.168.68.99")
    store.set_classification_override("00:11:32:aa:00:20", "Tablet")
    assert store.is_device_handheld(_NAS)


def test_trend_forecasts_do_not_call_a_sleeping_phone_critical(tmp_path):
    """Phones answer in 100-300 ms and lose pings while they sleep: every phone and tablet of the
    simulated home was CRITICAL in Trend Forecasts. A NAS with the same numbers stays CRITICAL."""
    from modules.metric_store import MetricStore
    from modules.trend_analyser import run_full_trend_report

    store = MetricStore(db_path=tmp_path / "trend.db")
    store.upsert_known_device(mac="f2:11:22:aa:01:01", ip=_PHONE, device_type="iPhone / iPad")
    store.upsert_known_device(mac="00:11:32:aa:00:20", ip=_NAS, device_type="File / NAS Server")
    now = int(time.time())
    for host in (_PHONE, _NAS):
        for i in range(200):
            store.record_rtt(host, 120.0 + i * 0.5, ts=now - (200 - i) * 300)
    report = run_full_trend_report(store)
    assert {r.host for r in report.results if r.severity == "CRITICAL"} == {_NAS}
    assert any("sleep" in r.summary for r in report.results if r.host == _PHONE)


# ── One ARP attack ───────────────────────────────────────────────────────────

_ROUTER_IP, _ROUTER_MAC = "192.168.68.1", "50:91:e3:10:20:01"
_BAD_IP, _BAD_MAC = "192.168.68.26", "24:0a:c4:aa:00:26"


def _arp_engine(tmp_path):
    from modules.alert_engine import AlertEngine
    from modules.arp_identity_triage import context_from_store
    from modules.metric_store import MetricStore

    store = MetricStore(db_path=tmp_path / "arp.db")
    store.upsert_known_device(mac=_ROUTER_MAC, ip=_ROUTER_IP, hostname="router")
    store.upsert_known_device(mac=_BAD_MAC, ip=_BAD_IP, hostname="plug")
    told = []
    engine = AlertEngine(store=store, on_alert=told.append)
    for rule in engine.get_rules():
        rule.enabled = rule.rule_type == "ARP_SPOOF"
    engine.set_arp_identity_context(lambda: context_from_store(store))
    return engine, told


def _attack_window(cache_poisoned: bool):
    """What the real sniffer reports when one device answers for the router's address."""
    scapy = pytest.importorskip("scapy.all")
    from modules.arp_monitor import ARPSniffer
    from tests._frames import facts
    events = []
    owner = _BAD_MAC if cache_poisoned else _ROUTER_MAC
    sniffer = ARPSniffer({_ROUTER_IP: owner, _BAD_IP: _BAD_MAC}, _ROUTER_IP, events.append, lambda _e: None)
    for ip, mac in ((_BAD_IP, _BAD_MAC), (_ROUTER_IP, _BAD_MAC), (_ROUTER_IP, _ROUTER_MAC),
                    (_ROUTER_IP, _BAD_MAC), (_ROUTER_IP, _ROUTER_MAC)):
        [fact] = facts("arp", scapy.Ether(src=mac, dst="ff:ff:ff:ff:ff:ff") / scapy.ARP(op=2, psrc=ip, hwsrc=mac))
        sniffer._handle(fact)
    return events


@pytest.mark.parametrize("cache_poisoned", [True, False])
def test_one_arp_attack_is_one_alert_that_names_the_intruder(tmp_path, cache_poisoned):
    """In the simulated home one attack gave three alerts, and once this PC's cache was poisoned
    the Critical one accused the real router of hijacking its own address."""
    from types import SimpleNamespace as NS
    engine, told = _arp_engine(tmp_path)
    events = _attack_window(cache_poisoned)
    assert len(events) >= 2
    for _check in range(4):                      # and the next checks find it again
        engine.evaluate_arp_watch_checks(NS(events=_attack_window(cache_poisoned)))
    assert [(a.severity, a.host) for a in told] == [("CRITICAL", _ROUTER_IP)]
    assert told[0].message.index(_BAD_MAC) < told[0].message.index(_ROUTER_MAC)
    assert "GATEWAY HIJACK" in told[0].message


def test_an_arp_warning_does_not_hide_the_attack_that_follows(tmp_path):
    """ARP Spoof Watch hands over one event at a time, the vague one first."""
    from types import SimpleNamespace as NS
    engine, told = _arp_engine(tmp_path)
    for event in _attack_window(True):
        engine.evaluate_arp_watch_checks(NS(events=[event]))
    assert [a.severity for a in told][-1] == "CRITICAL" and len(told) <= 2


def test_a_second_intruder_is_told_too(tmp_path):
    from types import SimpleNamespace as NS
    from modules.arp_monitor import SpoofEvent
    engine, told = _arp_engine(tmp_path)
    for mac in (_BAD_MAC, "de:ad:be:ef:00:01"):
        engine.evaluate_arp_watch_checks(NS(events=[SpoofEvent(
            event_type="GATEWAY_HIJACK", attacker_mac=mac, attacker_ip=_ROUTER_IP,
            victim_ip=_ROUTER_IP, original_mac=_ROUTER_MAC, verdict=f"{mac} claims it")]))
    assert len(told) == 2


def test_devices_are_found_on_a_linux_without_the_arp_command(tmp_path, monkeypatch, closed_kernel):
    """Ubuntu, Fedora and Debian no longer install `arp`: a scan there found nothing at all."""
    import modules.linux_net as linux_net
    import modules.utils_net as net
    table = tmp_path / "arp"
    table.write_text(
        "IP address       HW type     Flags       HW address            Mask     Device\n"
        "192.168.68.1     0x1         0x2         50:91:e3:10:20:01     *        eth0\n"
        "192.168.68.77    0x1         0x0         00:00:00:00:00:00     *        eth0\n")

    def _no_arp(cmd, **_kw):
        raise FileNotFoundError(cmd[0])
    monkeypatch.setattr(net.platform, "system", lambda: "Linux")
    monkeypatch.setattr(net.subprocess, "check_output", _no_arp)
    real = linux_net._arp_table
    monkeypatch.setattr(linux_net, "_arp_table", lambda: real(str(table)))
    assert net.get_arp_snapshot() == {"192.168.68.1": "50:91:e3:10:20:01"}
