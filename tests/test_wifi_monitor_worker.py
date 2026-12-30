"""Tests for workers/wifi_monitor_worker.py (RULE-T2)."""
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
    from workers.wifi_monitor_worker import WiFiMonitorWorker  # noqa: F401


def test_instantiation():
    from workers.wifi_monitor_worker import WiFiMonitorWorker
    w = WiFiMonitorWorker(iface="")
    assert not w.isRunning()
    _cleanup(w)


def test_signals_exist():
    from workers.wifi_monitor_worker import WiFiMonitorWorker
    w = WiFiMonitorWorker()
    assert hasattr(w, "frame_captured")
    assert hasattr(w, "error")
    assert hasattr(w, "status")
    assert hasattr(w, "unsupported")
    _cleanup(w)


def test_start_stop_lifecycle():
    """Worker must stop within 5 s after stop() is called."""
    from workers.wifi_monitor_worker import WiFiMonitorWorker
    errors = []
    w = WiFiMonitorWorker(iface="")
    w.error.connect(errors.append)
    w.start()
    time.sleep(0.5)
    w.stop()
    finished = w.wait(5000)
    assert finished, "WiFiMonitorWorker did not stop within 5 s"
    assert not w.isRunning()
    _cleanup(w)
    # Errors are allowed (scapy/Npcap missing in CI); thread must stop.


# ── What it does with an adapter (what a frame says: tests/test_nethelper_radio.py) ──

class _Air:
    """An adapter in monitor mode: one beacon at each look."""
    opened: list = []
    closed = 0

    def __init__(self, name, monitor=False):
        _Air.opened.append((name, monitor))

    def read(self, _wait_s):
        time.sleep(0.02)
        ap = "a491b1000001"
        frame = bytes.fromhex("0000080000000000" + "80000000" + "ff" * 6 + ap + ap + "0000") + bytes(12) + b"\x00\x04Home"
        return [(frame, len(frame)), (b"\x00" * 4, 4)]

    def close(self):
        _Air.closed += 1


def _run(monkeypatch, adapters, handle=_Air, iface="", system="win32", seconds=0.3):
    """Every signal of one run, and whether it ended after the stop."""
    from workers import wifi_monitor_worker as m
    _Air.opened, _Air.closed = [], 0
    monkeypatch.setattr(m.sys, "platform", system)
    monkeypatch.setattr(m.link_pcap, "user_names", lambda: adapters)
    monkeypatch.setattr(m.link_pcap, "PcapHandle", handle)
    said: list = []
    w = m.WiFiMonitorWorker(iface=iface)
    for name in ("frame_captured", "error", "status", "unsupported"):
        getattr(w, name).connect(lambda value, n=name: said.append((n, value)))
    w.start()
    time.sleep(seconds)
    w.stop()
    assert w.wait(3000), "it did not end"
    for _ in range(3):
        QApplication.instance().processEvents()
    _cleanup(w)
    return said


NAMES = {"Ethernet": r"\Device\NPF_{A}", "Wi-Fi": r"\Device\NPF_{B}"}


def test_a_frame_reaches_the_page(monkeypatch):
    said = _run(monkeypatch, NAMES)
    frames = [value for name, value in said if name == "frame_captured"]
    assert frames and {k: v for k, v in frames[0].items() if k != "ts"} == {
        "frame_type": "Beacon", "src": "a4:91:b1:00:00:01", "dst": "ff:ff:ff:ff:ff:ff", "ssid": "Home"}
    assert _Air.opened == [(NAMES["Wi-Fi"], True)] and _Air.closed == 1, "the wireless one, in monitor mode"
    assert [value for name, value in said if name == "status"] == ["Starting monitor mode on Wi-Fi…", "Capture stopped."]


def test_the_adapter_that_was_picked_is_the_one(monkeypatch):
    _run(monkeypatch, NAMES, iface="Ethernet", seconds=0.1)
    assert _Air.opened == [(NAMES["Ethernet"], True)]


def test_an_adapter_without_monitor_mode_is_a_soft_note_in_plain_words(monkeypatch):
    from nethelper.adapter import CaptureError

    def refuses(_name, monitor=False):
        raise CaptureError("network", "That device doesn't support monitor mode (-6)")
    said = _run(monkeypatch, NAMES, handle=refuses, seconds=0.1)
    [(kind, text)] = [s for s in said if s[0] != "status"]
    assert kind == "unsupported" and "Support raw 802.11 traffic" in text and "(-6)" not in text


@pytest.mark.parametrize("system, adapters", [("linux", NAMES), ("win32", {})])
def test_nothing_to_listen_with_is_an_error_and_an_empty_list(monkeypatch, system, adapters):
    from workers.wifi_monitor_worker import WiFiMonitorWorker
    said = _run(monkeypatch, adapters, system=system, seconds=0.1)
    assert said == [("error", "No wireless interface found.")] and _Air.opened == []
    assert WiFiMonitorWorker.list_interfaces() == []


def test_the_wireless_adapters_are_offered_first(monkeypatch):
    from workers import wifi_monitor_worker as m
    monkeypatch.setattr(m.sys, "platform", "win32")
    monkeypatch.setattr(m.link_pcap, "user_names", lambda: {"Ethernet": "a", "Intel(R) Wi-Fi 6 AX201": "b", "VPN": "c"})
    assert m.WiFiMonitorWorker.list_interfaces() == ["Intel(R) Wi-Fi 6 AX201", "Ethernet", "VPN"]
