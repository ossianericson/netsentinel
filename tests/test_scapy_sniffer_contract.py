"""Contract: every module that builds a scapy ``AsyncSniffer`` must work with
the installed scapy, driven through the REAL class rather than a stand-in.

scapy 2.8 raises ``ValueError("'timeout' isn't supported with AsyncSniffer")``
from the constructor. ARP Spoof Watch, DHCP Rogue Monitor, Rogue Bridge (STP)
and IoT Behaviour all passed ``timeout=``, so with scapy 2.8 each failed before
capturing anything. No test noticed, because none of them ever constructed a
real ``AsyncSniffer``, and without Npcap the capture fails earlier anyway.

Only ``AsyncSniffer.start`` is stubbed (no packets are captured, no Npcap or
admin rights needed); construction and ``stop()`` are scapy's own code.
"""
from __future__ import annotations

import threading
import time

import pytest

sendrecv = pytest.importorskip("scapy.sendrecv")
RealAsyncSniffer = sendrecv.AsyncSniffer


@pytest.fixture
def no_capture(monkeypatch):
    """Keep the real AsyncSniffer class but never open a capture socket."""
    started: list = []

    def _fake_start(self):
        started.append(self)

    monkeypatch.setattr(RealAsyncSniffer, "start", _fake_start)
    return started


def _assert_real_sniffer_without_timeout(sniffer) -> None:
    assert isinstance(sniffer, RealAsyncSniffer)
    assert "timeout" not in sniffer.kwargs


def test_arp_sniffer_starts_with_installed_scapy(no_capture):
    from modules import arp_monitor

    errors: list = []
    s = arp_monitor.ARPSniffer(
        baseline={}, gateway_ip=None, on_event=lambda e: None,
        on_error=errors.append, duration=5,
    )
    s.start()

    assert errors == []
    assert len(no_capture) == 1
    _assert_real_sniffer_without_timeout(s._sniffer)


def test_stp_sniffer_starts_with_installed_scapy(no_capture):
    from modules import stp_detector

    errors: list = []
    s = stp_detector.STPSniffer(
        gateway_mac=None, on_bpdu=lambda b: None, on_error=errors.append, timeout=5,
    )
    s.start()

    assert errors == []
    assert len(no_capture) == 1
    _assert_real_sniffer_without_timeout(s._sniffer)


def test_dhcp_detector_runs_with_installed_scapy(no_capture, monkeypatch):
    from modules import dhcp_detector

    sent: list = []
    monkeypatch.setattr(dhcp_detector, "sendp", lambda pkt, verbose=False: sent.append(pkt))
    errors: list = []
    d = dhcp_detector.DHCPDetector(on_offer=lambda o: None, on_error=errors.append, timeout=5)
    d.run()

    assert errors == []
    assert len(no_capture) == 1
    assert len(sent) == 1  # the DISCOVER still goes out
    _assert_real_sniffer_without_timeout(d._sniffer)


def _one_baseline():
    from modules.iot_baseline import DeviceBaseline

    b = DeviceBaseline(
        mac="aa:bb:cc:dd:ee:01", ip="192.168.1.50", device_type="IoT Device",
        vendor="Test", model="", known_ips=[], known_ports=[], avg_pps=0.0,
        sample_seconds=60, learned_at="2026-12-03T00:00:00",
    )
    return {b.mac: b}


def test_iot_monitor_with_duration_starts_and_stops_itself(no_capture):
    from modules.iot_baseline import IoTMonitor

    errors: list = []
    m = IoTMonitor(_one_baseline(), on_alert=lambda a: None, on_error=errors.append, duration=1)
    m.start()

    assert errors == []
    assert len(no_capture) == 1
    _assert_real_sniffer_without_timeout(m._sniffer)
    # The duration still bounds the run: the monitor stops itself afterwards.
    assert m._stop.wait(3.0), "IoTMonitor(duration=1) never stopped itself"


def test_iot_learn_completes_with_installed_scapy(no_capture, tmp_path):
    from modules import iot_baseline

    devices = [{"ip": "192.168.1.50", "mac": "aa:bb:cc:dd:ee:01",
                "device_type": "IoT Device", "vendor": "Test", "model": ""}]
    path = tmp_path / "iot_baseline.json"

    baselines = iot_baseline.learn(devices, duration_s=1, baseline_path=path)

    assert len(no_capture) == 1
    _assert_real_sniffer_without_timeout(no_capture[0])
    assert "aa:bb:cc:dd:ee:01" in baselines
    assert path.exists()


def test_iot_learn_waits_out_its_duration_then_stops_the_sniffer(monkeypatch, tmp_path):
    """With a live capture thread, learn() must bound the sniff by duration_s
    (join with a timeout, then stop) instead of waiting for a timeout that
    the constructor can no longer take."""
    from modules import iot_baseline

    stopped = threading.Event()

    def _fake_start(self):
        # A capture thread that runs until stopped, like a real one.
        self.running = True
        self.continue_sniff = True

        def _loop():
            while self.continue_sniff:
                time.sleep(0.02)
            self.running = False

        def _stop_cb():
            self.continue_sniff = False
            stopped.set()

        self.stop_cb = _stop_cb
        self.thread = threading.Thread(target=_loop, daemon=True)
        self.thread.start()

    monkeypatch.setattr(RealAsyncSniffer, "start", _fake_start)
    devices = [{"ip": "192.168.1.50", "mac": "aa:bb:cc:dd:ee:01",
                "device_type": "IoT Device", "vendor": "Test", "model": ""}]

    t0 = time.monotonic()
    iot_baseline.learn(devices, duration_s=1, baseline_path=tmp_path / "b.json")
    elapsed = time.monotonic() - t0

    assert stopped.is_set(), "learn() returned without stopping its sniffer"
    assert 0.9 <= elapsed < 5.0
