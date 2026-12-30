"""
Per-device bandwidth monitor.

Counts bytes per source/destination MAC address of the frames that pass by.
No routing or flow export needed — works on any LAN by watching raw frames.

Each sample window (default 5 s) emits a snapshot dict:
    { mac: {"rx_bps": float, "tx_bps": float, "rx_bytes": int, "tx_bytes": int} }

"tx" = frames originating FROM this MAC (src == mac)
"rx" = frames destined  TO   this MAC (dst == mac, excluding broadcasts)

Listening needs a driver or a right (modules/capture.py). Without it on_error says so.
"""

import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from modules.capture import Capture


# ── Data classes ──────────────────────────────────────────────────────────────

@dataclass
class BandwidthEntry:
    mac: str
    ip: str = ""
    label: str = ""           # hostname or vendor label supplied by caller
    rx_bytes: int = 0
    tx_bytes: int = 0
    # Bits per second. v2.8.0 stored bytes per second here while every consumer
    # (Bandwidth Usage "kbps"/"Mbps" columns, Network Map overlay) read bits,
    # so per-device rates showed 8x too low (trust week, D2).
    rx_bps: float = 0.0
    tx_bps: float = 0.0

    @property
    def total_bps(self) -> float:
        return self.rx_bps + self.tx_bps

    @property
    def total_mbps(self) -> float:
        return self.total_bps / 1_000_000


@dataclass
class BandwidthSnapshot:
    entries: List[BandwidthEntry] = field(default_factory=list)
    window_s: float = 5.0
    timestamp: float = field(default_factory=time.time)
    missed: int = 0           # frames that came too fast to be counted: the real rates are higher


# ── Counter sniffer ───────────────────────────────────────────────────────────

class BandwidthSniffer:
    """
    Counts bytes per MAC in rolling windows.
    Call snapshot() to get the current window and reset counters.
    """

    def __init__(self):
        self._lock   = threading.Lock()
        self._tx: Dict[str, int] = {}   # mac → bytes sent
        self._rx: Dict[str, int] = {}   # mac → bytes received
        self._sniffer: Optional[Capture] = None

    def _handle(self, fact: list) -> None:
        """Counted once a second: [sender MAC, receiver MAC, frames, bytes]"""
        src, dst, _frames, size = fact
        with self._lock:
            self._tx[src] = self._tx.get(src, 0) + size
            if not int(dst[:2], 16) & 1:          # broadcast and multicast are nobody's download
                self._rx[dst] = self._rx.get(dst, 0) + size

    def start(self) -> Capture:
        self._sniffer = Capture("frames", self._handle)
        self._sniffer.start()
        return self._sniffer

    def stop(self) -> None:
        if self._sniffer:
            self._sniffer.stop()

    def snapshot(self, window_s: float, label_map: Dict[str, str]) -> BandwidthSnapshot:
        """
        Grab current counters, reset them, and return a BandwidthSnapshot.
        *label_map* is {mac: label_string} for display purposes.
        """
        with self._lock:
            tx = dict(self._tx)
            rx = dict(self._rx)
            self._tx.clear()
            self._rx.clear()

        all_macs = set(tx) | set(rx)
        entries: List[BandwidthEntry] = []
        for mac in all_macs:
            tx_b = tx.get(mac, 0)
            rx_b = rx.get(mac, 0)
            entries.append(BandwidthEntry(
                mac=mac,
                label=label_map.get(mac, mac),
                tx_bytes=tx_b,
                rx_bytes=rx_b,
                tx_bps=tx_b * 8 / window_s if window_s > 0 else 0,
                rx_bps=rx_b * 8 / window_s if window_s > 0 else 0,
            ))
        entries.sort(key=lambda e: e.total_bps, reverse=True)
        return BandwidthSnapshot(entries=entries, window_s=window_s)


# ── Continuous monitor (used by worker) ──────────────────────────────────────

class BandwidthMonitor:
    """
    Runs a BandwidthSniffer and emits a new BandwidthSnapshot every
    *interval_s* seconds until stop() is called.
    """

    def __init__(
        self,
        interval_s: float = 5.0,
        on_snapshot: Optional[Callable[[BandwidthSnapshot], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
        label_map: Optional[Dict[str, str]] = None,
        stop_event: Optional[threading.Event] = None,
    ):
        self.interval_s = interval_s
        self.on_snapshot = on_snapshot or (lambda s: None)
        self.on_error    = on_error    or (lambda m: None)
        self.label_map   = label_map   or {}
        self.stop_event  = stop_event  or threading.Event()

    def run(self):
        sniffer = BandwidthSniffer()
        capture = sniffer.start()
        counted_s, missed = 0.0, 0
        try:
            while not self.stop_event.is_set():
                problem = capture.wait(self.interval_s, self.stop_event)
                if problem:      # not "no traffic" (RULE-SURF1)
                    self.on_error(f"Packet capture is not running: {problem}")
                    return
                # The counters come once a second, so a window of five seconds holds four, five or six of
                # them: a rate is by the seconds that they cover, not by the clock here.
                with capture.telling:
                    snap = sniffer.snapshot(max(capture.counted_s - counted_s, 0.001), self.label_map)
                    snap.missed = capture.missed - missed
                    counted_s, missed = capture.counted_s, capture.missed
                self.on_snapshot(snap)
        finally:
            sniffer.stop()

    def stop(self):
        self.stop_event.set()
