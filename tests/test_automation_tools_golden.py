"""Golden tests for Automation (audit A8): known input, known right answer.

Trigger tests run on a real MetricStore, REST tests on the real Flask app. The MQTT client
is a recorder with paho's own call signatures; the live check against a mosquitto broker is
described in the audit doc.
"""
from __future__ import annotations

import datetime
import json
import time
from types import SimpleNamespace

import pytest

GW = "192.168.1.1"


@pytest.fixture
def store(tmp_path):
    from modules.metric_store import MetricStore
    s = MetricStore(tmp_path / "golden.db")
    yield s
    s.close()


def _checks(store, rtts, state="UP"):
    """One availability check a minute, the newest now; -1 = no answer."""
    now = int(time.time())
    for i, rtt in enumerate(rtts):
        ts = now - 60 * (len(rtts) - 1 - i)
        store.record_rtt(GW, rtt, ts=ts)
        store.record_device_state(ip=GW, mac="", hostname="", state="DOWN" if rtt < 0 else state, rtt_ms=rtt, ts=ts)


def _fires(expression: str, store) -> bool:
    from modules.trigger_expression import TriggerRule, evaluate
    fired, _value, error = evaluate(TriggerRule(id="x", name="x", expression=expression), store)
    assert error == ""
    return fired


# ── Custom Triggers ───────────────────────────────────────────────────────────

def test_packet_loss_trigger_can_fire(store):
    """It read a column that nothing fills: loss% was 0 for every host."""
    _checks(store, [5.0, -1.0, 5.0, -1.0] * 10)
    assert _fires(f'loss%["{GW}"] > 40', store)
    assert not _fires(f'loss%["{GW}"] > 60', store)
    assert _fires(f'avg(loss%["{GW}"], 20m) > 40', store)


def test_one_lost_ping_is_no_packet_loss_alarm(store):
    _checks(store, [5.0] * 40 + [-1.0] + [5.0] * 15)
    assert not _fires(f'loss%["{GW}"] > 5', store)


@pytest.mark.parametrize("expression", [
    'uptime%["10.9.9.9"] < 95', 'NOT (rtt["10.9.9.9"] < 100)', 'state["10.9.9.9"] != "UP"',
    'NOT state["10.9.9.9"] == "UP"', 'rtt["10.9.9.9"] != 5'])
def test_no_data_never_fires(store, expression):
    assert not _fires(expression, store)


def test_no_data_on_one_side_does_not_hide_the_other(store):
    _checks(store, [200.0] * 5)
    assert _fires(f'rtt["10.9.9.9"] > 5 OR rtt["{GW}"] > 100', store)
    assert not _fires(f'rtt["10.9.9.9"] > 5 AND rtt["{GW}"] > 100', store)


def test_a_state_from_before_the_pc_slept_does_not_fire(store):
    old = int(time.time()) - 40 * 60
    store.record_device_state(ip=GW, mac="", hostname="", state="DOWN", rtt_ms=-1.0, ts=old)
    assert not _fires(f'state["{GW}"] == "DOWN"', store)


def test_state_names_are_checked_and_ignore_case(store):
    from modules.trigger_expression import TriggerRule
    _checks(store, [-1.0])
    assert _fires(f'state["{GW}"] == "down"', store)

    def problem(expression):
        return TriggerRule(id="x", name="x", expression=expression).validate()
    assert problem(f'state["{GW}"] == "DOWN"') is None
    assert "UP, DEGRADED, DOWN" in problem(f'state["{GW}"] == "OFFLINE"')
    assert problem(f'state["{GW}"] > 3')


def test_every_example_is_valid_and_means_what_it_says():
    from modules.trigger_expression import TriggerRule, preview_expression
    from ui.pages.trigger_builder_page import _example_expressions
    examples = dict(_example_expressions())
    assert all(TriggerRule(id="x", name="x", expression=e).validate() is None for e in examples.values())
    assert "24h" in preview_expression(examples["Low uptime (24 h)"])


def test_one_unreadable_rule_does_not_delete_the_others(tmp_path, monkeypatch):
    from modules import trigger_expression as m
    monkeypatch.setattr(m, "get_app_data_dir", lambda: tmp_path)
    good = {"id": "a", "name": "A", "expression": f'rtt["{GW}"] > 5'}
    (tmp_path / "trigger_rules.json").write_text(json.dumps([{**good, "new_field": 1}, good]))
    assert [r.id for r in m.load_rules()] == ["a"]


def test_custom_triggers_respect_maintenance_windows(tmp_path, monkeypatch, store):
    from modules import trigger_expression as m
    from ui.pages.trigger_builder_page import TriggerBuilderPage
    monkeypatch.setattr(m, "get_app_data_dir", lambda: tmp_path)
    m.save_rules([m.TriggerRule(id="a", name="A", expression=f'rtt["{GW}"] > 100')])
    _checks(store, [200.0] * 5)
    page = TriggerBuilderPage(store=store)
    page._auto_eval_timer.stop()
    page.set_maintenance_checker(lambda host: "Router update" if host == GW else None)
    assert page.evaluate_all() == []
    page.set_maintenance_checker(lambda host: None)
    assert [t.rule_name for t in page.evaluate_all()] == ["A"]


# ── MQTT / Home Assistant ─────────────────────────────────────────────────────

class _Client:
    """paho's client, recording what it is asked to do."""
    made: list = []

    def __init__(self, *args, client_id="", protocol=None):
        self.args, self.client_id = args, client_id
        self.messages: list = []
        self.closed = False
        _Client.made.append(self)

    def will_set(self, *_a, **_k): pass
    def username_pw_set(self, *_a): pass
    def loop_start(self): pass
    def loop_stop(self): self.closed = True
    def disconnect(self): pass

    def connect(self, *_a, **_k):
        self.on_connect(self, None, {}, 0)

    def publish(self, topic, payload=None, qos=0, retain=False):
        self.messages.append((topic, payload, retain))
        return SimpleNamespace(wait_for_publish=lambda _t=None: None)

    def last(self, topic):
        return next((p for t, p, _r in reversed(self.messages) if t == topic), None)


@pytest.fixture
def mqtt(monkeypatch):
    from modules import mqtt_publisher as m
    _Client.made = []
    monkeypatch.setattr(m, "_PAHO_AVAILABLE", True)
    monkeypatch.setattr(m, "mqtt", SimpleNamespace(
        Client=_Client, MQTTv311=4, CallbackAPIVersion=SimpleNamespace(VERSION1="v1")), raising=False)
    publisher = m.MqttPublisher()
    publisher.configure(host="broker")
    publisher._connect_bg()
    return publisher


PRINTER = {"mac": "AA:BB:CC:00:11:22", "ip": "192.168.1.9", "hostname": "printer", "vendor": "Brother"}
STATE = "netsentinel/devices/aa_bb_cc_00_11_22/state"


def test_known_devices_are_present_and_come_back(mqtt):
    """Only devices never seen before were announced: no entity for the rest, and one that
    left once stayed "off" for good."""
    client = _Client.made[-1]
    mqtt.publish_presence([PRINTER])
    assert client.last(STATE) == "ON"
    mqtt.publish_device_event("left", PRINTER)
    assert client.last(STATE) == "OFF"
    mqtt.publish_presence([PRINTER])
    assert client.last(STATE) == "ON"


def test_home_assistant_config(mqtt):
    client = _Client.made[-1]
    mqtt.publish_presence([PRINTER])
    mqtt.publish_uptime_state(GW, "UP", 4.24)
    device = json.loads(client.last("homeassistant/binary_sensor/netsentinel_aa_bb_cc_00_11_22/config"))
    rtt = json.loads(client.last("homeassistant/sensor/netsentinel_rtt_192_168_1_1/config"))
    for config in (device, rtt):
        assert config["availability_topic"] == "netsentinel/status"
        assert "retain" not in config, "not an option of a sensor"
    assert device["device"]["manufacturer"] == "Brother"
    assert "via_device" not in device["device"], "names a device that does not exist"
    assert (rtt["device_class"], rtt["unit_of_measurement"], rtt["state_class"]) == (
        "duration", "ms", "measurement")


def test_a_device_that_is_down_shows_no_old_ping_time(mqtt):
    client = _Client.made[-1]
    mqtt.publish_uptime_state(GW, "UP", 4.24)
    assert client.last("netsentinel/uptime/192_168_1_1/rtt") == "4.2"
    mqtt.publish_uptime_state(GW, "DOWN", -1.0)
    assert client.last("netsentinel/uptime/192_168_1_1/rtt") == "None"
    assert json.loads(client.last("netsentinel/uptime/192_168_1_1/state"))["rtt_ms"] is None


def test_unchanged_values_are_sent_once_per_connection(mqtt):
    client = _Client.made[-1]
    for _ in range(5):
        mqtt.publish_presence([PRINTER])
    assert sum(1 for t, _p, _r in client.messages if "/config" in t) == 1
    client.on_connect(client, None, {}, 0)
    mqtt.publish_presence([PRINTER])
    assert sum(1 for t, _p, _r in client.messages if "/config" in t) == 2


def test_reconnect_ends_the_first_client(mqtt):
    """Two clients under one name throw each other off the broker, over and over."""
    first = _Client.made[-1]
    mqtt._connect_bg()
    assert first.closed and len(_Client.made) == 2
    assert first.args == ("v1",) and first.client_id.startswith("netsentinel-")


def test_goodbye_marks_the_entities_offline(mqtt):
    client = _Client.made[-1]
    mqtt.disconnect()
    assert client.last("netsentinel/status") == "offline" and client.closed


def test_the_page_shows_the_status_it_was_just_told(monkeypatch):
    from PyQt6.QtCore import QMetaObject

    from ui.pages.mqtt_page import MqttPage
    page = MqttPage()
    monkeypatch.setattr(QMetaObject, "invokeMethod", lambda obj, name, *_a: getattr(obj, name)())
    page._on_status_changed(True, "Connected to broker:1883")
    assert page._status_lbl.text().startswith("Connected")


# ── Joined / left: Automation Hooks and MQTT ──────────────────────────────────

def _device(mac: str, ip: str, name: str = ""):
    return {"mac": mac, "ip": ip, "hostname": name, "vendor": "Brother", "device_type": ""}


def test_device_events_reach_hooks_with_every_field(store, monkeypatch):
    """Hooks hung on the alert rules: "device left" is off there by default, and the event
    held only the MAC, so a hook for a hostname or an IP address never matched."""
    from modules import device_tracker as m
    from ui.scan_wiring import ScanResultMixin
    clock = [int(time.time())]
    monkeypatch.setattr(m.time, "time", lambda: clock[0])
    tracker = m.DeviceTracker(store)
    router, tablet = _device("a0:00:00:00:00:01", GW), _device("a0:00:00:00:00:02", "192.168.1.7", "tablet")
    hooks: list = []
    mqtt_events: list = []
    present: list = []
    host = SimpleNamespace(
        _automation_page=SimpleNamespace(evaluate_event=lambda kind, e: hooks.append((kind, e))),
        _mqtt_page=SimpleNamespace(on_device_event=lambda kind, e: mqtt_events.append((kind, e["ip"])),
                                   on_devices_present=lambda d: present.append(len(d))))

    def scan(*devices):
        ScanResultMixin._forward_device_events(host, tracker.process_scan(list(devices)), list(devices))
    scan(router, tablet)                 # first scan ever: a starting point
    assert hooks == [] and present == [2]
    clock[0] += 2 * 3600
    scan(router)                         # gone for two hours
    clock[0] += 60
    scan(router, tablet)                 # and back
    assert [(kind, e["hostname"], e["ip"]) for kind, e in hooks] == [
        ("device_left", "tablet", "192.168.1.7"), ("device_joined", "tablet", "192.168.1.7")]
    assert mqtt_events == [("left", "192.168.1.7"), ("joined", "192.168.1.7")]


def _argv(monkeypatch, rule_args: str, event: dict):
    from modules import automation_hooks as m
    ran: list = []

    def popen(argv, **_k):
        ran.append(argv)
        raise FileNotFoundError
    monkeypatch.setattr(m.subprocess, "Popen", popen)
    engine = m.AutomationEngine.__new__(m.AutomationEngine)
    engine._run_rule(m.AutomationRule(name="x", script_path="notify.bat", args=rule_args), event, None)
    return ran[0]


def test_a_hostname_cannot_add_arguments(monkeypatch):
    argv = _argv(monkeypatch, "--name $HOSTNAME --ip $IP",
                 {"hostname": 'tv --run "evil" & calc', "ip": GW})
    assert argv[0:2] == ["notify.bat", "--name"] and argv[3:] == ["--ip", GW]
    assert "&" not in argv[2] and '"' not in argv[2]


@pytest.mark.parametrize("field, wanted, event", [
    ("alert_level", "HIGH", {"alert_level": "CRITICAL"}),
    ("mac", "AA-BB-CC-00-11-22", {"mac": "aa:bb:cc:00:11:22"})])
def test_hook_filters_match_what_users_type(field, wanted, event):
    from modules.automation_hooks import AutomationEngine, AutomationRule
    engine = AutomationEngine.__new__(AutomationEngine)
    assert engine._matches(AutomationRule(match_field=field, match_value=wanted), event)


# ── REST API ──────────────────────────────────────────────────────────────────

@pytest.fixture
def api(store, monkeypatch):
    pytest.importorskip("flask")
    from modules import rest_api
    monkeypatch.setattr(rest_api, "get_stored_api_key", lambda: "key")
    client = rest_api.create_app(store).test_client()
    return lambda path, **headers: client.get(path, headers={"X-API-Key": "key", **headers})


def test_uptime_is_rounded_like_the_page(api, store):
    """99.996 % read as 100 here and as less than 100 on Uptime & SLA."""
    now = int(time.time())
    rows = [{"ip": GW, "state": "UP", "rtt_ms": 1.0, "ts": now} for _ in range(29999)]
    store.query_device_state_since = lambda _ip, _since: rows + [
        {"ip": GW, "state": "DOWN", "rtt_ms": -1.0, "ts": now}]
    assert api(f"/uptime/{GW}").get_json()["uptime_pct"] == 99.99


@pytest.mark.parametrize("hours", ["nan", "-5", "0", "soon"])
def test_a_bad_hours_value_is_a_400(api, hours):
    for path in ("/alerts", "/speed-history", f"/uptime/{GW}"):
        assert api(f"{path}?hours={hours}").status_code == 400


def test_dashboard_is_not_served_under_another_name(api):
    """It holds the API key, and a website can point its own name at 127.0.0.1."""
    assert api("/dashboard", Host="127.0.0.1:8765").status_code == 200
    assert api("/dashboard", Host="localhost:8765").status_code == 200
    assert api("/dashboard", Host="evil.example:8765").status_code == 403


# ── Schedules and maintenance windows ─────────────────────────────────────────

def test_first_scheduled_scan_is_a_starting_point():
    """Every device was "new": 25 alerts and a HIGH RISK one at each start."""
    from modules.scheduler import ScanScheduler
    alerts: list = []
    scheduler = ScanScheduler(on_alert=lambda title, _m: alerts.append(title), notify_desktop=False)

    def scan(*devices):
        result = scheduler._diff({"devices": list(devices)})
        scheduler._alert(result)
        return result
    router = {**_device("A0:00:00:00:00:01", GW), "risk_level": "HIGH"}
    scan(router)
    assert alerts == []
    assert scan(router, _device("a0:00:00:00:00:02", "192.168.1.7")).new_devices[0]["ip"] == "192.168.1.7"
    moved = scan({**router, "ip": "192.168.1.2"})
    assert [(d["prev_ip"], d["ip"]) for d in moved.changed_devices] == [(GW, "192.168.1.2")]


def test_a_skipped_check_comes_back_after_the_window(monkeypatch):
    """A nightly window could hold a daily or weekly check off for good."""
    from workers import proactive_probe_worker as m
    slept = [0]
    ran: list = []
    worker = m.ProactiveProbeWorker(probe=lambda: ran.append(slept[0]) or worker.stop(),
                                    interval_s=7 * 24 * 3600)

    def sleep(seconds):
        slept[0] += seconds
        assert slept[0] < 2 * 3600, "still waiting for the whole interval"
    monkeypatch.setattr(m.time, "sleep", sleep)
    worker.set_maintenance_checker(lambda: slept[0] < 3600)
    worker.run()
    assert ran and 3600 <= ran[0] <= 3600 + 600


def test_window_from_eight_to_eight_is_the_whole_day():
    from modules.maintenance_window import MaintenanceWindow
    assert MaintenanceWindow("x", 0, 0, daily_start_hour=8, daily_end_hour=8).is_currently_active


def test_a_window_means_local_time():
    """Guard: the times that the page saves are the user's own wall clock."""
    from PyQt6.QtCore import QDateTime

    from modules.maintenance_window import MaintenanceWindow
    now = datetime.datetime.now()
    picked = [QDateTime.fromString((now + datetime.timedelta(minutes=m)).strftime("%Y-%m-%d %H:%M"),
                                   "yyyy-MM-dd HH:mm").toSecsSinceEpoch() for m in (-5, 5)]
    assert MaintenanceWindow("x", *picked).is_currently_active
