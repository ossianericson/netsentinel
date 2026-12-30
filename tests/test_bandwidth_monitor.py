"""Tests for modules/bandwidth_monitor.py — per-device bandwidth monitor."""
import threading
import time

from modules.bandwidth_monitor import (
    BandwidthEntry,
    BandwidthMonitor,
    BandwidthSnapshot,
)


def test_import():
    from modules import bandwidth_monitor as m
    assert hasattr(m, "BandwidthMonitor")
    assert hasattr(m, "BandwidthSniffer")


def test_bandwidth_entry_defaults():
    entry = BandwidthEntry(mac="aa:bb:cc:dd:ee:ff")
    assert entry.mac == "aa:bb:cc:dd:ee:ff"
    assert entry.rx_bytes == 0
    assert entry.tx_bytes == 0
    assert entry.rx_bps == 0.0


def test_bandwidth_snapshot_fields():
    entry = BandwidthEntry(mac="aa:bb:cc:dd:ee:ff")
    snap = BandwidthSnapshot(entries={"aa:bb:cc:dd:ee:ff": entry}, window_s=5.0, timestamp=time.time())
    assert snap.window_s == 5.0
    assert "aa:bb:cc:dd:ee:ff" in snap.entries


def test_monitor_instantiates():
    mon = BandwidthMonitor()
    assert mon is not None
    assert mon.interval_s == 5.0


def test_monitor_stop_sets_event():
    mon = BandwidthMonitor()
    assert not mon.stop_event.is_set()
    mon.stop()
    assert mon.stop_event.is_set()


def test_monitor_run_without_a_capture_calls_error(monkeypatch):
    """No driver or no right used to look like a network without traffic, for as long as it ran."""
    from tests._frames import DeadCapture
    monkeypatch.setattr("modules.bandwidth_monitor.Capture", DeadCapture)
    errors, snapshots = [], []
    mon = BandwidthMonitor(on_error=errors.append, on_snapshot=snapshots.append)
    mon.run()
    assert len(errors) == 1
    assert "no capture rights" in errors[0]
    assert snapshots == []


def test_snapshot_rates_are_bits_per_second():
    """Golden case (trust week, D2): 1,250,000 bytes in 1 s is 10 Mbps.

    v2.8.0 stored bytes/s in *_bps, so Bandwidth Usage and the Network Map showed
    1.25 "Mbps" for the same traffic Live Bandwidth (iface_bw_worker, bytes * 8)
    showed as 10 Mbps.
    """
    from modules.bandwidth_monitor import BandwidthSniffer
    from modules.topology_cytoscape import _bw_label

    sniffer = BandwidthSniffer()
    sniffer._tx["aa:bb:cc:dd:ee:01"] = 1_000_000
    sniffer._rx["aa:bb:cc:dd:ee:01"] = 250_000
    entry = sniffer.snapshot(1.0, {}).entries[0]

    assert entry.tx_bps == 8_000_000
    assert entry.rx_bps == 2_000_000
    assert entry.total_mbps == 10.0
    live_bandwidth_formula = (1_250_000 * 8) / (1.0 * 1_000_000)   # workers/iface_bw_worker.py
    assert entry.total_mbps == live_bandwidth_formula
    assert _bw_label(entry.total_bps) == "10.0 Mbps"


def test_snapshot_divides_by_the_window_it_was_given():
    from modules.bandwidth_monitor import BandwidthSniffer

    sniffer = BandwidthSniffer()
    sniffer._tx["aa:bb:cc:dd:ee:01"] = 125_000
    assert sniffer.snapshot(0.5, {}).entries[0].tx_bps == 2_000_000


# ── Counting real frames ──────────────────────────────────────────────────────

def test_bytes_belong_to_the_sender_and_to_one_receiver():
    """Broadcast and multicast, IPv6 groups (33:33:...) too, are nobody's download."""
    from modules.bandwidth_monitor import BandwidthSniffer
    from tests._frames import facts

    def frame(dst, size):
        return bytes.fromhex(dst.replace(":", "")) + bytes.fromhex("0200000000aa") + b"\x08\x00" + bytes(size - 14)
    sniffer = BandwidthSniffer()
    for fact in facts("frames", frame("02:00:00:00:00:bb", 1000), frame("02:00:00:00:00:bb", 500),
                      frame("ff:ff:ff:ff:ff:ff", 60), frame("01:00:5e:00:00:fb", 60), frame("33:33:00:00:00:fb", 60)):
        sniffer._handle(fact)
    found = {e.mac: (e.tx_bytes, e.rx_bytes) for e in sniffer.snapshot(1.0, {}).entries}
    assert found == {"02:00:00:00:00:aa": (1680, 0), "02:00:00:00:00:bb": (0, 1500)}


def test_a_rate_is_by_the_seconds_that_were_counted(monkeypatch):
    """The counters come once a second: a window of the page holds four, five or six of them."""
    class _Ticks:
        exception, missed, counted_s = None, 0, 0.0

        def __init__(self, _what, on_fact):
            self.telling, self._on_fact, self._seconds = threading.Lock(), on_fact, iter([4.0, 6.0, 5.0])
            self.thread = None

        def start(self):
            pass

        def stop(self, join=True):
            pass

        def wait(self, _seconds, stop):
            seconds = next(self._seconds, None)
            if seconds is None:
                stop.set()
                return ""
            self.counted_s += seconds
            self.missed += 3
            self._on_fact(["02:00:00:00:00:aa", "02:00:00:00:00:bb", 1, int(125_000 * seconds)])
            return ""
    monkeypatch.setattr("modules.bandwidth_monitor.Capture", _Ticks)
    snapshots: list = []
    BandwidthMonitor(on_snapshot=snapshots.append).run()
    assert [s.window_s for s in snapshots[:3]] == [4.0, 6.0, 5.0]
    assert [round(s.entries[0].total_bps) for s in snapshots[:3]] == [1_000_000] * 3
    assert [s.missed for s in snapshots[:3]] == [3, 3, 3]
