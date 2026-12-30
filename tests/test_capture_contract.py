"""Contract: every module that listens to the network works with the real ``modules.capture.Capture``,
rather than with a stand-in.

scapy 2.8 took one argument less than 2.7, and ARP Spoof Watch, DHCP Rogue Monitor, Rogue Bridge (STP)
and IoT Behaviour all failed before they heard anything. No test noticed, because none of them ever
built a real capture, and without Npcap it failed earlier anyway.

Only the network adapter is replaced here: no driver and no rights are needed. Everything between it and
the module is the shipped code.
"""
from __future__ import annotations

import threading
import time

import pytest

from modules import capture as the_door
from modules.utils_net import capture_failure
from nethelper import frames
from nethelper.adapter import Adapter, CaptureError

ME = Adapter("eth0", "02:00:00:00:00:10", "192.168.1.9", 24, True)
OTHER = "02:00:00:00:00:20"


class _Wire:
    """The adapter: says who opened it, for what, and hands over one frame of each kind."""
    opened: list = []
    sent: list = []
    refuses = None

    def __init__(self, adapter, what, promiscuous=True):
        if _Wire.refuses:
            raise _Wire.refuses
        _Wire.opened.append((adapter.name, what))
        self._waiting = [(f, len(f)) for f in _FRAMES.get(what, [])]
        self.closed = False

    def read(self, wait_s):
        batch, self._waiting = self._waiting, []
        time.sleep(0 if batch else min(wait_s, 0.02))
        return batch

    def send(self, frame):
        _Wire.sent.append(frame)

    def lost(self):
        return 0

    def close(self):
        self.closed = True


def _udp(src, dst, sport, dport, data):
    packet = frames.ipv4(src, dst, frames.UDP, frames.udp(src, dst, sport, dport, data))
    return frames.ethernet(ME.mac, OTHER, frames.IPV4, packet)


def _offer() -> bytes:
    options = bytes([53, 1, 2, 54, 4, 192, 168, 1, 1, 3, 4, 192, 168, 1, 1, 255])
    return _udp("192.168.1.1", "255.255.255.255", 67, 68, bytes(16) + bytes([192, 168, 1, 77]) + bytes(216)
                + bytes.fromhex("63825363") + options)


_FRAMES = {
    "arp": [frames.arp_request(OTHER, "192.168.1.20", "192.168.1.9")],
    "stp": [bytes.fromhex("0180c2000000" + OTHER.replace(":", "") + "0026424203" + "0000000000") + bytes(38)],
    "lldp": [bytes.fromhex("0180c200000e" + OTHER.replace(":", "") + "88cc020704" + OTHER.replace(":", "") + "0000").ljust(60, b"\0")],
    "dns": [_udp("192.168.1.20", "192.168.1.1", 5000, 53, b"\0\1\1\0\0\1" + bytes(6) + b"\1a\1b\0\0\1\0\1")],
    "dhcp": [_offer()],
    "frames": [b"\xff" * 6 + bytes.fromhex(OTHER.replace(":", "")) + b"\x08\x06" + bytes(46)],
    "flows": [frames.ethernet(ME.mac, OTHER, frames.IPV4, frames.ipv4(
        "192.168.1.50", "9.9.9.9", frames.TCP, frames.tcp_syn("192.168.1.50", "9.9.9.9", 5000, 8443, 1)))],
}


@pytest.fixture(autouse=True)
def wire(monkeypatch):
    _Wire.opened, _Wire.sent, _Wire.refuses = [], [], None
    monkeypatch.setattr(the_door.net_helper, "in_use", lambda: False)
    monkeypatch.setattr(the_door.ops.link, "adapters", lambda: [ME])
    monkeypatch.setattr(the_door.ops.link, "FrameSocket", _Wire)


def _until(condition, seconds=3.0):
    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        time.sleep(0.01)
    assert condition()


def _ends(sniffer) -> None:
    sniffer.stop()
    _until(lambda: not sniffer._sniffer.running)
    assert sniffer._sniffer.exception is None


def test_arp_spoof_watch_hears_arp():
    from modules import arp_monitor
    s = arp_monitor.ARPSniffer(baseline={}, gateway_ip=None, on_event=print, on_error=pytest.fail, duration=5)
    s.start()
    _until(lambda: s.packet_count == 1)
    assert _Wire.opened == [("eth0", "arp")]
    _ends(s)


def test_rogue_bridge_hears_stp():
    from modules import stp_detector
    s = stp_detector.STPSniffer(gateway_mac=None, on_bpdu=print, on_error=pytest.fail, timeout=5)
    s.start()
    _until(lambda: s.frame_count == 1)
    assert _Wire.opened == [("eth0", "stp")]
    _ends(s)


def test_dhcp_rogue_monitor_asks_and_hears_the_offer():
    from modules import dhcp_detector
    offers: list = []
    s = dhcp_detector.DHCPDetector(on_offer=offers.append, on_error=pytest.fail, timeout=5)
    s.run()
    _until(lambda: offers)
    assert offers[0].offered_ip == "192.168.1.77" and _Wire.opened == [("eth0", "dhcp")]
    assert _Wire.sent and all(frame[:6] == b"\xff" * 6 for frame in _Wire.sent)     # the DISCOVER still goes out
    _ends(s)


def test_broadcast_storm_counts_frames():
    from modules import storm_analyser
    result = storm_analyser.scan(duration=1)
    assert result.total_broadcast == 1 and result.storm_level == "CLEAN" and _Wire.opened == [("eth0", "frames")]


@pytest.mark.parametrize("protocol", ["ARP", "DNS"])
def test_live_mode_hears_its_protocol(protocol):
    from modules.live_protocol_feed import LiveProtocolFeed
    events: list = []
    s = LiveProtocolFeed(protocol, on_event=events.append, on_error=pytest.fail)
    s.start()
    _until(lambda: events)
    assert events[0].src_ip == "192.168.1.20" and _Wire.opened == [("eth0", protocol.lower())]
    _ends(s)


@pytest.mark.parametrize("monitor", ["bandwidth", "apps"])
def test_the_traffic_monitors_count(monitor):
    from modules.app_traffic_classifier import AppTrafficMonitor
    from modules.bandwidth_monitor import BandwidthMonitor
    stop, snapshots = threading.Event(), []
    kind = BandwidthMonitor if monitor == "bandwidth" else AppTrafficMonitor
    m = kind(interval_s=1.2, on_snapshot=snapshots.append, on_error=pytest.fail, stop_event=stop)
    thread = threading.Thread(target=m.run, daemon=True)
    thread.start()
    _until(lambda: snapshots, 5)
    stop.set()
    thread.join(3)
    assert not thread.is_alive()
    assert len(snapshots[0].entries if monitor == "bandwidth" else snapshots[0].hosts) == 1
    assert _Wire.opened == [("eth0", "frames" if monitor == "bandwidth" else "flows")]


def test_lldp_finds_a_neighbor():
    from modules.lldp_scanner import scan_lldp_neighbors
    [neighbor] = scan_lldp_neighbors("", timeout=1)
    assert neighbor.chassis_id == OTHER and neighbor.local_ip == ME.address and _Wire.opened == [("eth0", "lldp")]


# ── IoT Behaviour ─────────────────────────────────────────────────────────────

DEVICES = [{"ip": "192.168.1.50", "mac": "aa:bb:cc:dd:ee:01", "device_type": "IoT Device", "vendor": "Test", "model": ""}]


def _one_baseline():
    from modules.iot_baseline import DeviceBaseline

    b = DeviceBaseline(
        mac="aa:bb:cc:dd:ee:01", ip="192.168.1.50", device_type="IoT Device",
        vendor="Test", model="", known_ips=[], known_ports=[], avg_pps=0.0,
        sample_seconds=60, learned_at="2026-12-03T00:00:00",
    )
    return {b.mac: b}


def test_iot_monitor_with_duration_starts_and_stops_itself():
    from modules.iot_baseline import IoTMonitor
    alerts: list = []
    m = IoTMonitor(_one_baseline(), on_alert=alerts.append, on_error=pytest.fail, duration=2)
    m.start()
    # The duration still bounds the run: the monitor stops itself afterwards.
    assert m._stop.wait(4.0), "IoTMonitor(duration=2) never stopped itself"
    _until(lambda: not m._sniffer.running)
    assert {a.alert_type for a in alerts} == {"NEW_DEST", "NEW_PORT"} and _Wire.opened == [("eth0", "flows")]


def test_iot_learn_waits_out_its_duration_and_keeps_what_it_heard(tmp_path):
    from modules import iot_baseline
    path = tmp_path / "iot_baseline.json"
    t0 = time.monotonic()
    baselines = iot_baseline.learn(DEVICES, duration_s=1, baseline_path=path)
    assert 0.9 <= time.monotonic() - t0 < 5.0
    learned = baselines["aa:bb:cc:dd:ee:01"]
    assert (learned.known_ips, learned.known_ports) == (["9.9.9.9"], [8443]) and path.exists()


# ── No driver, no right ───────────────────────────────────────────────────────

@pytest.fixture
def refused():
    _Wire.refuses = CaptureError("no_permission", "Operation not permitted")


def test_iot_learn_without_a_right_is_no_empty_baseline(refused, tmp_path):
    """An empty one would later raise an alert for every address the device talks to."""
    from modules import iot_baseline
    with pytest.raises(CaptureError):
        iot_baseline.learn(DEVICES, duration_s=1, baseline_path=tmp_path / "b.json")
    assert not (tmp_path / "b.json").exists()


def test_iot_monitor_and_live_mode_report_it(refused):
    from modules.iot_baseline import IoTMonitor
    from modules.live_protocol_feed import LiveProtocolFeed
    for make in (lambda errors: IoTMonitor(_one_baseline(), on_alert=pytest.fail, on_error=errors.append),
                 lambda errors: LiveProtocolFeed("ARP", on_event=pytest.fail, on_error=errors.append)):
        errors: list = []
        make(errors).start()
        _until(lambda: errors)
        assert len(errors) == 1 and "Operation not permitted" in errors[0]


def test_a_sniffer_that_could_not_open_the_adapter_says_why(refused):
    from modules import arp_monitor
    s = arp_monitor.ARPSniffer(baseline={}, gateway_ip=None, on_event=print, on_error=pytest.fail, duration=5)
    s.start()
    _until(lambda: capture_failure(s._sniffer) == "Operation not permitted")
