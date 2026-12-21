"""Tests for modules/bandwidth_monitor.py — per-device bandwidth monitor."""
from modules.bandwidth_monitor import (
    SCAPY_AVAILABLE,
    BandwidthEntry,
    BandwidthMonitor,
    BandwidthSnapshot,
)


def test_import():
    from modules import bandwidth_monitor as m
    assert hasattr(m, "SCAPY_AVAILABLE")
    assert hasattr(m, "BandwidthMonitor")
    assert hasattr(m, "BandwidthSniffer")


def test_scapy_flag_is_bool():
    assert isinstance(SCAPY_AVAILABLE, bool)


def test_bandwidth_entry_defaults():
    entry = BandwidthEntry(mac="aa:bb:cc:dd:ee:ff")
    assert entry.mac == "aa:bb:cc:dd:ee:ff"
    assert entry.rx_bytes == 0
    assert entry.tx_bytes == 0
    assert entry.rx_bps == 0.0


def test_bandwidth_snapshot_fields():
    entry = BandwidthEntry(mac="aa:bb:cc:dd:ee:ff")
    import time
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


def test_monitor_run_no_scapy_calls_error(monkeypatch):
    monkeypatch.setattr("modules.bandwidth_monitor.SCAPY_AVAILABLE", False)
    errors = []
    mon = BandwidthMonitor(on_error=errors.append)
    mon.run()
    assert len(errors) == 1
    assert "Scapy" in errors[0]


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
