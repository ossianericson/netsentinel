"""
Module 3 — Broadcast & Multicast Storm Analyser

Samples all interfaces for a configurable number of seconds using Scapy.
Calculates broadcast/multicast packet rates and identifies top offenders.
Requires administrator / root privileges and Scapy.
"""

import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from modules.utils_net import capture_failure

SCAPY_AVAILABLE = False
try:
    from scapy.all import AsyncSniffer  # type: ignore
    SCAPY_AVAILABLE = True
except ImportError:
    pass  # non-fatal

BROADCAST_MAC = "ff:ff:ff:ff:ff:ff"


def _own_macs() -> set:
    """This PC's own adapter addresses, lower-case with colons."""
    try:
        import psutil
        return {a.address.replace("-", ":").lower()
                for addrs in psutil.net_if_addrs().values() for a in addrs
                if a.family == psutil.AF_LINK and a.address}
    except Exception:
        return set()   # own traffic is then counted like everyone else's

# Default thresholds (packets / second)
THRESHOLD_WARNING = 50
THRESHOLD_STORM = 150


@dataclass
class StormResult:
    duration_seconds: int = 0
    total_broadcast: int = 0
    total_multicast: int = 0
    total_unicast: int = 0
    bcast_per_sec: float = 0.0
    mcast_per_sec: float = 0.0
    bcast_ratio: float = 0.0          # broadcast / total
    top_sources: List[tuple] = field(default_factory=list)  # [(mac, count)]
    storm_level: str = "CLEAN"        # CLEAN / WARNING / STORM
    plain_verdict: str = ""
    rogue_matches: List[str] = field(default_factory=list)  # MACs appearing in both Module1 & this


def scan(
    duration: int = 10,
    warn_threshold: int = THRESHOLD_WARNING,
    storm_threshold: int = THRESHOLD_STORM,
    known_rogue_macs: Optional[List[str]] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
    on_error: Optional[Callable[[str], None]] = None,
    stop_event: Optional[threading.Event] = None,
) -> StormResult:
    """
    Sniff all packets for `duration` seconds and return a StormResult.
    """
    result = StormResult(duration_seconds=duration)
    _on_error = on_error or (lambda m: None)

    if not SCAPY_AVAILABLE:
        msg = (
            "Scapy is not installed — storm analysis unavailable.\n"
            "Install: pip install scapy\n"
            "Windows also needs Npcap: https://npcap.com"
        )
        _on_error(msg)
        result.plain_verdict = msg
        result.storm_level = "UNKNOWN"
        return result

    bcast_count: int = 0
    mcast_count: int = 0
    unicast_count: int = 0
    src_counter: Dict[str, int] = defaultdict(int)
    bcast_by_src: Dict[str, int] = defaultdict(int)
    lock = threading.Lock()

    def _handle(pkt):
        nonlocal bcast_count, mcast_count, unicast_count
        try:
            # Bytes, not a scapy layer: 802.3 frames (STP, a looped switch) are no Ether.
            raw = bytes(pkt)
            if len(raw) < 14:
                return
            dst, src = raw[:6].hex(":"), raw[6:12].hex(":")
            with lock:
                if dst == BROADCAST_MAC:
                    bcast_count += 1
                    src_counter[src] += 1
                    bcast_by_src[src] += 1
                elif raw[0] & 1:   # the group bit: any multicast address
                    mcast_count += 1
                    src_counter[src] += 1
                else:
                    unicast_count += 1
        except Exception:
            pass  # non-fatal

    sniffer = AsyncSniffer(prn=_handle, store=False)
    try:
        sniffer.start()
    except Exception as exc:
        msg = (
            f"Failed to start packet capture: {exc}\n"
            "Run as Administrator/root and ensure Npcap is installed."
        )
        _on_error(msg)
        result.plain_verdict = msg
        result.storm_level = "UNKNOWN"
        return result

    # Wait for the sniff duration — check stop_event each second for cooperative
    # cancellation, mirroring modules/stp_detector.py.
    started = time.monotonic()
    failure = ""
    for i in range(duration):
        if stop_event and stop_event.is_set():
            if progress_cb:
                progress_cb("Storm scan cancelled.")
            break
        time.sleep(1)
        failure = capture_failure(sniffer)
        if failure:
            break
        if progress_cb:
            progress_cb(f"Storm analysis: {duration - i - 1}s remaining...")

    elapsed = max(time.monotonic() - started, 1.0)   # shorter than asked when stopped early
    if failure:
        # Nothing was measured: not "0 packets/sec, no storm" (RULE-SURF1).
        _on_error(f"Packet capture did not start: {failure}")
        result.plain_verdict = "Storm analysis could not run — packet capture did not start on this PC."
        result.storm_level = "UNKNOWN"
        return result
    sniffer.stop()

    total = bcast_count + mcast_count + unicast_count
    bps = bcast_count / elapsed
    mps = mcast_count / elapsed
    # A device scan of this PC asks for every address by broadcast. That is not the
    # network's traffic, so it may explain a high rate but never be called a storm.
    own_bps = sum(n for mac, n in bcast_by_src.items() if mac in _own_macs()) / elapsed
    others_bps = bps - own_bps
    ratio = bcast_count / max(total, 1)

    top5 = sorted(src_counter.items(), key=lambda x: x[1], reverse=True)[:5]

    rogue_matches: List[str] = []
    # Determine storm level
    if others_bps >= storm_threshold:
        level = "STORM"
    elif bps >= warn_threshold:
        level = "WARNING"
    else:
        level = "CLEAN"

    # Only when there is a problem to explain: someone is always in the top five.
    if known_rogue_macs and level != "CLEAN":
        rogue_set = {m.lower() for m in known_rogue_macs}
        rogue_matches = [mac for mac, _ in top5 if mac in rogue_set]

    # Plain verdict
    if level == "STORM":
        verdict = (
            f"BROADCAST STORM DETECTED: {bps:.1f} broadcast packets/sec "
            f"(threshold: {storm_threshold}/s). "
            "Your network is being flooded, which will cause severe slowdowns and outages."
        )
    elif level == "WARNING":
        verdict = (
            f"Elevated broadcast traffic: {bps:.1f} packets/sec "
            f"(warning threshold: {warn_threshold}/s). "
            "Monitor closely — this can degrade network performance."
        )
        if own_bps > others_bps:
            verdict = (
                f"{own_bps:.1f} of {bps:.1f} broadcast packets/sec came from this PC itself. A "
                "device scan does that. Run the test again when no scan is running; if it stays "
                "high, a program on this PC is the cause."
            )
    else:
        verdict = (
            f"Broadcast traffic is normal: {bps:.1f} packets/sec. "
            f"Multicast: {mps:.1f}/sec. No storm conditions detected."
        )

    if rogue_matches:
        verdict += (
            f" Start with {', '.join(rogue_matches)}: among the largest senders, and Devices "
            "already marks it as high risk."
        )

    result.total_broadcast = bcast_count
    result.total_multicast = mcast_count
    result.total_unicast = unicast_count
    result.bcast_per_sec = round(bps, 2)
    result.mcast_per_sec = round(mps, 2)
    result.bcast_ratio = round(ratio, 4)
    result.top_sources = top5
    result.storm_level = level
    result.rogue_matches = rogue_matches
    result.plain_verdict = verdict
    return result
