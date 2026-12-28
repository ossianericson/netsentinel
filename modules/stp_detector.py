"""
Module 2 — STP / BPDU Rogue Bridge Detector

Uses Scapy raw packet capture to listen for 802.1D / RSTP / MSTP BPDUs.
Requires administrator / root privileges and Scapy + Npcap (Windows).

Gracefully degrades if Scapy is unavailable or privileges are insufficient.
"""

import logging
import struct
import threading
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

from modules.utils_net import capture_failure

SCAPY_AVAILABLE = False
try:
    from scapy.all import AsyncSniffer  # type: ignore
    SCAPY_AVAILABLE = True
except ImportError:
    pass  # non-fatal

_log = logging.getLogger(__name__)

# STP multicast destination MAC
STP_MULTICAST = "01:80:c2:00:00:00"
STP_DSAP_SSAP = 0x42

# A root counts once it was announced in this many frames. A switch that has just been
# plugged in calls itself root in its first frame, until it hears the real one.
ROOT_MIN_FRAMES = 2


def _same_device_mac(a: str, b: str) -> bool:
    """True when two MACs belong to one box: equal, or neighbours from its own block. A
    router's bridge address is usually its LAN address give or take the last digits, or
    the same address with the locally-administered bit set."""
    try:
        x, y = (bytes.fromhex(m.replace(":", "")) for m in (a, b))
    except ValueError:
        return False
    if len(x) != 6 or len(y) != 6:
        return False
    return (x[0] | 2) == (y[0] | 2) and x[1:5] == y[1:5]


@dataclass
class BPDUInfo:
    src_mac: str
    interface: str
    bpdu_type: str           # "Config", "TCN", "RST", "MST"
    root_priority: int = 0
    root_mac: str = ""
    bridge_priority: int = 0
    bridge_mac: str = ""
    hello_time: float = 0.0
    max_age: float = 0.0
    forward_delay: float = 0.0
    root_path_cost: int = 0
    is_rogue: bool = False
    verdict: str = ""


def _parse_bpdu(raw_payload: bytes, src_mac: str, iface: str) -> Optional[BPDUInfo]:
    """Parse raw LLC+BPDU bytes after the Ethernet header."""
    try:
        # Expect LLC header: DSAP, SSAP, Control (3 bytes)
        if len(raw_payload) < 3:
            return None
        dsap, ssap = raw_payload[0], raw_payload[1]
        if dsap != STP_DSAP_SSAP or ssap != STP_DSAP_SSAP:
            return None

        bpdu = raw_payload[3:]  # skip LLC
        if len(bpdu) < 4:
            return None

        bpdu_type_raw = bpdu[3]

        type_map = {0x00: "Config", 0x80: "TCN", 0x02: "RST", 0x03: "MST"}
        bpdu_type = type_map.get(bpdu_type_raw, f"Unknown(0x{bpdu_type_raw:02x})")

        info = BPDUInfo(src_mac=src_mac, interface=iface, bpdu_type=bpdu_type)

        if bpdu_type == "Config" and len(bpdu) >= 35:
            root_pri = struct.unpack_from(">H", bpdu, 5)[0]
            root_mac_bytes = bpdu[7:13]
            root_mac = ":".join(f"{b:02x}" for b in root_mac_bytes)
            root_cost = struct.unpack_from(">I", bpdu, 13)[0]
            bridge_pri = struct.unpack_from(">H", bpdu, 17)[0]
            bridge_mac_bytes = bpdu[19:25]
            bridge_mac = ":".join(f"{b:02x}" for b in bridge_mac_bytes)
            max_age = struct.unpack_from(">H", bpdu, 29)[0] / 256.0
            hello_time = struct.unpack_from(">H", bpdu, 31)[0] / 256.0
            fwd_delay = struct.unpack_from(">H", bpdu, 33)[0] / 256.0

            info.root_priority = root_pri
            info.root_mac = root_mac
            info.root_path_cost = root_cost
            info.bridge_priority = bridge_pri
            info.bridge_mac = bridge_mac
            info.hello_time = hello_time
            info.max_age = max_age
            info.forward_delay = fwd_delay

        elif bpdu_type in ("RST", "MST") and len(bpdu) >= 36:
            root_pri = struct.unpack_from(">H", bpdu, 5)[0]
            root_mac_bytes = bpdu[7:13]
            root_mac = ":".join(f"{b:02x}" for b in root_mac_bytes)
            root_cost = struct.unpack_from(">I", bpdu, 13)[0]
            bridge_pri = struct.unpack_from(">H", bpdu, 17)[0]
            bridge_mac_bytes = bpdu[19:25]
            bridge_mac = ":".join(f"{b:02x}" for b in bridge_mac_bytes)
            hello_time = struct.unpack_from(">H", bpdu, 31)[0] / 256.0
            max_age = struct.unpack_from(">H", bpdu, 29)[0] / 256.0
            fwd_delay = struct.unpack_from(">H", bpdu, 33)[0] / 256.0

            info.root_priority = root_pri
            info.root_mac = root_mac
            info.root_path_cost = root_cost
            info.bridge_priority = bridge_pri
            info.bridge_mac = bridge_mac
            info.hello_time = hello_time
            info.max_age = max_age
            info.forward_delay = fwd_delay

        return info
    except Exception:
        return None


class STPSniffer:
    """
    Async BPDU sniffer.  Call start(), then stop() after desired duration.
    Fires on_bpdu callback for each detected BPDU.
    """

    def __init__(
        self,
        gateway_mac: Optional[str],
        on_bpdu: Callable[[BPDUInfo], None],
        on_error: Callable[[str], None],
        timeout: int = 30,
    ):
        self.gateway_mac = (gateway_mac or "").lower()
        self.on_bpdu = on_bpdu
        self.on_error = on_error
        self.timeout = timeout
        self._sniffer = None
        self.frame_count = 0
        self._roots: Dict[str, int] = {}   # root MAC → frames that named it
        self._seen: set = set()            # what on_bpdu has already been told

    def _handle_packet(self, pkt):
        try:
            # Read the bytes, not a scapy layer: a BPDU is an 802.3 frame, which scapy
            # builds as Dot3. Asking for Ether threw away every BPDU there ever was.
            raw = bytes(pkt)
            if raw[:6].hex(":") != STP_MULTICAST:
                return
            src = raw[6:12].hex(":")
            info = _parse_bpdu(raw[14:], src, str(getattr(pkt, "sniffed_on", "") or "?"))
            if info is None:
                return
            self.frame_count += 1
            if info.root_mac:
                self._roots[info.root_mac] = self._roots.get(info.root_mac, 0) + 1
            self._judge(info)

            # Frames repeat every 2 seconds; each distinct one is reported once.
            key = (info.src_mac, info.root_mac, info.bpdu_type, info.is_rogue)
            if key not in self._seen:
                self._seen.add(key)
                self.on_bpdu(info)
        except Exception:
            _log.debug("STP frame could not be read", exc_info=True)

    def _is_router(self, mac: str) -> bool:
        return bool(self.gateway_mac) and _same_device_mac(mac, self.gateway_mac)

    def _judge(self, info: BPDUInfo) -> None:
        """Rogue = two devices act as root at the same time, and this one is not the router.

        One root that is not the router is the normal state of a network with a managed
        switch (the lowest bridge ID wins), so that alone is named and never an alarm.
        """
        if not info.root_mac:
            info.verdict = f"STP frame from {info.src_mac} (type: {info.bpdu_type})."
            return
        timing = f"Hello Time: {info.hello_time:.1f}s, Forward Delay: {info.forward_delay:.1f}s."
        rivals = sorted(m for m, n in self._roots.items()
                        if m != info.root_mac and n >= ROOT_MIN_FRAMES)
        if self._is_router(info.root_mac):
            info.verdict = f"STP frame from {info.src_mac} — your router is the Root Bridge. {timing}"
        elif rivals and self._roots[info.root_mac] >= ROOT_MIN_FRAMES:
            info.is_rogue = True
            other = "your router" if any(map(self._is_router, rivals)) else rivals[0]
            info.verdict = (
                f"TWO ROOT BRIDGES: {info.root_mac} (announced by {info.src_mac}, priority "
                f"{info.root_priority}) and {other} both act as the network's Root Bridge. "
                f"Each time that changes, traffic can stop for up to {2 * info.forward_delay:.0f}s. "
                f"FIX: Unplug the network cable of {info.root_mac} and scan again."
            )
        elif self.gateway_mac:
            info.verdict = (
                f"STP frame from {info.src_mac} — the Root Bridge is {info.root_mac} "
                f"(priority {info.root_priority}), not your router. That is normal when it is a "
                f"network switch of yours; look it up under Devices if you don't know it. {timing}"
            )
        else:
            info.verdict = (
                f"STP frame from {info.src_mac} (type: {info.bpdu_type}). "
                f"Root: {info.root_mac}, Priority: {info.root_priority}."
            )

    def start(self):
        if not SCAPY_AVAILABLE:
            self.on_error(
                "Scapy is not installed. Install it with: pip install scapy\n"
                "On Windows you also need Npcap from https://npcap.com"
            )
            return
        try:
            self._sniffer = AsyncSniffer(
                filter="ether dst 01:80:c2:00:00:00",
                prn=self._handle_packet,
                store=False,
            )  # no timeout=: scapy 2.8 rejects it; scan() stops the sniffer
            self._sniffer.start()
        except Exception as exc:
            self.on_error(
                f"Failed to start packet capture: {exc}\n"
                "Make sure you are running as Administrator/root and Npcap is installed."
            )

    def stop(self):
        try:
            if self._sniffer:
                self._sniffer.stop()
        except Exception:
            pass  # non-fatal


def scan(
    gateway_mac: Optional[str],
    on_bpdu: Callable[[BPDUInfo], None],
    on_error: Callable[[str], None],
    duration: int = 30,
    progress_cb: Optional[Callable[[str], None]] = None,
    stop_event: Optional[threading.Event] = None,
) -> dict:
    """
    Blocking scan — listens for BPDUs for `duration` seconds.
    Fires callbacks for each event.  Returns summary dict.
    """
    if not SCAPY_AVAILABLE:
        msg = (
            "Scapy is not installed.\n"
            "Install: pip install scapy\n"
            "Windows also needs Npcap: https://npcap.com\n"
            "Then restart the tool as Administrator."
        )
        on_error(msg)
        return {"error": msg, "bpdus": [], "rogue_count": 0, "total_bpdus": 0,
                "plain_verdict": "STP scan could not run — the packet capture library is missing."}

    found: List[BPDUInfo] = []
    lock = threading.Lock()

    def _collect(info: BPDUInfo):
        with lock:
            found.append(info)
        on_bpdu(info)

    sniffer = STPSniffer(
        gateway_mac=gateway_mac,
        on_bpdu=_collect,
        on_error=on_error,
        timeout=duration,
    )
    if progress_cb:
        progress_cb(f"Listening for STP/BPDU frames for {duration} seconds...")
    sniffer.start()
    failure = ""

    # Wait for sniffer timeout — check stop_event each second for cooperative cancellation
    import time
    for i in range(duration):
        if stop_event and stop_event.is_set():
            if progress_cb:
                progress_cb("STP scan cancelled.")
            break
        time.sleep(1)
        failure = capture_failure(sniffer._sniffer)
        if failure:
            break
        if progress_cb:
            remaining = duration - i - 1
            progress_cb(f"STP scan: {remaining}s remaining...")

    sniffer.stop()

    if failure or sniffer._sniffer is None:
        # Nothing was listened to: not "no frames seen" (RULE-SURF1).
        plain = "STP scan could not run — packet capture did not start on this PC."
        if failure:
            on_error(f"Packet capture did not start: {failure}")
        return {"error": failure or plain, "bpdus": [], "rogue_count": 0,
                "total_bpdus": 0, "plain_verdict": plain}

    rogue = {b.root_mac: b for b in found if b.is_rogue}
    roots = sorted({b.root_mac for b in found if b.root_mac})
    if rogue:
        plain = " | ".join(b.verdict for b in list(rogue.values())[:3])
    elif found:
        plain = f"{sniffer.frame_count} STP frame(s) captured, one Root Bridge — no conflict. "
        if not roots:
            plain = f"{sniffer.frame_count} STP frame(s) captured, none names a Root Bridge."
        elif gateway_mac and not all(sniffer._is_router(r) for r in roots):
            plain += (f"It is {roots[0]}, not your router: normal when that is a network switch "
                      "of yours. Look it up under Devices if you don't know it.")
        else:
            plain += "It is your router." if gateway_mac else f"It is {roots[0]}."
    else:
        plain = (
            "No STP/BPDU frames detected during the scan window. "
            "This is normal if your network has no managed switches."
        )

    return {
        "bpdus": found,
        "rogue_count": len(rogue),
        "total_bpdus": sniffer.frame_count,
        "plain_verdict": plain,
    }
