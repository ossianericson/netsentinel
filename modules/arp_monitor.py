"""
Module 9 — ARP Spoof / MITM Detector

Builds a trusted MAC→IP baseline from the current ARP table, then sniffs
live ARP replies to detect:

  1. IP takeover  — a new MAC claims an IP that already has an owner
  2. Gateway MAC  — any device advertising the gateway IP with a different MAC
  3. Gratuitous ARP flood — a device repeatedly broadcasting its own MAC
     (common stealth-MITM technique)  4. MAC clone / dual-claim — the same MAC appears on two different IP
     addresses simultaneously (possible MAC cloning or spoof)
Requires Scapy + admin / root for raw packet capture.
Gracefully degrades when Scapy is unavailable.
"""

import threading
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from modules.utils_net import capture_failure, get_arp_snapshot

SCAPY_AVAILABLE = False
try:
    from scapy.all import AsyncSniffer, ARP, Ether  # type: ignore
    SCAPY_AVAILABLE = True
except ImportError:
    pass  # non-fatal


#: Not a device: an address still being looked up, and the one that means "everybody".
#: Neither can own an IP, so neither can take one over.
_PLACEHOLDER_MACS = frozenset({"00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"})


# ── Data classes ──────────────────────────────────────────────────────────────

@dataclass
class SpoofEvent:
    # "IP_TAKEOVER" | "GATEWAY_HIJACK" | "GRAT_FLOOD" | "MAC_CLONE" | "DUAL_CLAIM"
    event_type: str
    attacker_mac: str
    attacker_ip: str
    victim_ip: str           # IP that was stolen / hijacked
    original_mac: str        # MAC that previously owned victim_ip (empty for flood)
    is_rogue: bool = True
    verdict: str = ""
    # ── Live facts from this capture window, read by arp_identity_triage ──
    flip_count: int = 0                 # owner changes for victim_ip so far, this one included
    concurrent_claim: bool = False      # a displaced owner answered for victim_ip again
    attacker_other_ips: List[str] = field(default_factory=list)  # other IPs attacker_mac answered for
    self_announce: bool = False         # GRAT_FLOOD: announcing the binding already in the cache
    related_takeover: bool = False      # MAC_CLONE: this MAC also took over an address
    assessment: Optional[object] = None  # ArpAssessment, set by AlertEngine


@dataclass
class ARPScanResult:
    events: List[SpoofEvent] = field(default_factory=list)
    baseline: Dict[str, str] = field(default_factory=dict)   # ip → mac
    total_arp_packets: int = 0
    plain_verdict: str = ""
    error: str = ""          # the capture could not run: no answer to give


# ── Baseline builder ──────────────────────────────────────────────────────────

def _build_baseline() -> Dict[str, str]:
    """{ip: mac} from the ARP cache, through the app's one reader: the parser that lived
    here only knew the Windows layout, so Linux and macOS started without a baseline."""
    try:
        return {ip: mac for ip, mac in get_arp_snapshot().items()
                if mac not in _PLACEHOLDER_MACS}
    except Exception:
        return {}   # no baseline: only changes seen during the capture count


# ── Sniffer ───────────────────────────────────────────────────────────────────

class ARPSniffer:
    def __init__(
        self,
        baseline: Dict[str, str],
        gateway_ip: Optional[str],
        on_event: Callable[[SpoofEvent], None],
        on_error: Callable[[str], None],
        duration: int = 30,
        stop_event: Optional[threading.Event] = None,
    ):
        self.baseline   = dict(baseline)   # mutable working copy
        self.gateway_ip = gateway_ip
        self.on_event   = on_event
        self.on_error   = on_error
        self.duration   = duration
        self.stop_event = stop_event or threading.Event()
        self._sniffer   = None
        self._grat_count: Dict[str, int] = {}   # mac → gratuitous count
        self._mac_to_ips: Dict[str, set]  = {}   # mac → set of seen IPs
        self._mac_clone_alerted: set      = set() # macs already fired MAC_CLONE
        # Per-IP ownership history for this window (arp_identity_triage reads
        # the facts these produce): every MAC that has owned the IP, how many
        # times the owner changed, and which IPs already raised DUAL_CLAIM.
        self._ip_owners: Dict[str, set]   = {}
        self._ip_flips: Dict[str, int]    = {}
        self._dual_claimed: set           = set()
        self._takeover_macs: set          = set()
        self.packet_count = 0

    def _handle(self, pkt):
        try:
            if not (pkt.haslayer(ARP) and pkt.haslayer(Ether)):
                return
            arp = pkt[ARP]
            # Only care about ARP replies (op=2) and gratuitous ARPs (op=1 where src==dst)
            if arp.op not in (1, 2):
                return

            self.packet_count += 1
            src_ip  = arp.psrc
            src_mac = arp.hwsrc.lower()
            if src_mac in _PLACEHOLDER_MACS:
                return
            prior_mac = self.baseline.get(src_ip)   # the binding before this packet

            # Gratuitous ARP: sender and target IP are the same. It claims a
            # binding exactly as a reply does, so after counting it falls
            # through to the same ownership check (RULE-ARP1).
            gratuitous = arp.op == 1 and arp.psrc == arp.pdst
            if gratuitous:
                self._grat_count[src_mac] = self._grat_count.get(src_mac, 0) + 1
                if self._grat_count[src_mac] == 5:   # threshold: 5 in the scan window
                    evt = SpoofEvent(
                        event_type="GRAT_FLOOD",
                        attacker_mac=src_mac,
                        attacker_ip=src_ip,
                        victim_ip=src_ip,
                        original_mac="",
                        # Re-announcing the binding the cache already holds is
                        # smart-TV/IoT chatter, not poisoning -- unless the IP
                        # changed owner this window: a poisoner's first packet
                        # rewrote the working baseline, so its later ones
                        # "match" it (RULE-ARP1).
                        self_announce=(prior_mac == src_mac
                                       and src_ip not in self._ip_flips),
                        verdict=(
                            f"GRATUITOUS ARP FLOOD: {src_mac} ({src_ip}) is sending "
                            "repeated unprompted ARP announcements — common MITM/stealth "
                            "poisoning technique. Investigate this device."
                        ),
                    )
                    self.on_event(evt)

            if arp.op != 2 and not gratuitous:
                return

            # ARP Reply or announcement — check for IP takeover
            known_mac = self.baseline.get(src_ip)

            if known_mac and known_mac != src_mac:
                owners = self._ip_owners.setdefault(src_ip, {known_mac})
                flips = self._ip_flips[src_ip] = self._ip_flips.get(src_ip, 0) + 1
                if src_mac in owners:
                    # A displaced owner is answering again: two MACs are claiming
                    # this IP at the same time. Report it once per IP; the
                    # back-and-forth that follows is the same incident.
                    if src_ip not in self._dual_claimed:
                        self._dual_claimed.add(src_ip)
                        self.on_event(SpoofEvent(
                            event_type="DUAL_CLAIM",
                            attacker_mac=known_mac,
                            attacker_ip=src_ip,
                            victim_ip=src_ip,
                            original_mac=src_mac,
                            flip_count=flips,
                            concurrent_claim=True,
                            verdict=(
                                f"DUAL CLAIM: {src_ip} is being answered by both {src_mac} "
                                f"and {known_mac} at the same time. That is the signature "
                                "of an active ARP-poisoning (MITM) attack, or of two devices "
                                "configured with the same static IP. Check both devices."
                            ),
                        ))
                    self.baseline[src_ip] = src_mac
                    return
                owners.add(src_mac)
                self._takeover_macs.add(src_mac)
                # Is this the gateway being hijacked?
                if self.gateway_ip and src_ip == self.gateway_ip:
                    etype = "GATEWAY_HIJACK"
                    msg   = (
                        f"GATEWAY HIJACK: {src_mac} is now claiming gateway IP "
                        f"{src_ip} which was previously owned by {known_mac}. "
                        "All your traffic may be passing through this device. "
                        "FIX: Run as Administrator, check device list immediately."
                    )
                else:
                    etype = "IP_TAKEOVER"
                    msg   = (
                        f"ARP SPOOF: {src_mac} is claiming {src_ip}, previously "
                        f"owned by {known_mac}. Classic MITM attack pattern."
                    )
                evt = SpoofEvent(
                    event_type=etype,
                    attacker_mac=src_mac,
                    attacker_ip=src_ip,
                    victim_ip=src_ip,
                    original_mac=known_mac,
                    verdict=msg,
                    flip_count=flips,
                    attacker_other_ips=sorted(self._mac_to_ips.get(src_mac, set()) - {src_ip}),
                )
                self.on_event(evt)

            # Update working baseline with what we see
            self.baseline[src_ip] = src_mac

            # ── MAC clone / dual-claim detection ─────────────────────────
            if src_mac not in self._mac_to_ips:
                self._mac_to_ips[src_mac] = set()
            prev_ips = self._mac_to_ips[src_mac]
            if prev_ips and src_ip not in prev_ips and src_mac not in self._mac_clone_alerted:
                other_ip = next(iter(prev_ips))
                evt = SpoofEvent(
                    event_type="MAC_CLONE",
                    attacker_mac=src_mac,
                    attacker_ip=src_ip,
                    victim_ip=other_ip,
                    original_mac=src_mac,
                    verdict=(
                        f"MAC CLONE/DUAL-CLAIM: {src_mac} is seen on both {src_ip} and "
                        f"{other_ip} simultaneously. Possible MAC cloning attack or "
                        "misconfigured VM/container. Investigate both addresses."
                    ),
                    related_takeover=src_mac in self._takeover_macs,
                )
                self.on_event(evt)
                self._mac_clone_alerted.add(src_mac)
            self._mac_to_ips[src_mac].add(src_ip)

        except Exception:
            pass  # non-fatal

    def start(self):
        if not SCAPY_AVAILABLE:
            self.on_error(
                "Scapy is not installed. Install it with: pip install scapy\n"
                "On Windows you also need Npcap from https://npcap.com"
            )
            return
        try:
            self._sniffer = AsyncSniffer(
                filter="arp",
                prn=self._handle,
                store=False,
            )  # no timeout=: scapy 2.8 rejects it; scan() stops the sniffer
            self._sniffer.start()
        except Exception as exc:
            self.on_error(
                f"Failed to start ARP capture: {exc}\n"
                "Run as Administrator/root with Npcap installed."
            )

    def stop(self):
        try:
            if self._sniffer:
                self._sniffer.stop()
        except Exception:
            pass  # non-fatal


# ── Public scan entry point ───────────────────────────────────────────────────

def scan(
    gateway_ip: Optional[str] = None,
    on_event: Optional[Callable[[SpoofEvent], None]] = None,
    on_error: Optional[Callable[[str], None]] = None,
    duration: int = 30,
    progress_cb: Optional[Callable[[str], None]] = None,
    stop_event: Optional[threading.Event] = None,
) -> ARPScanResult:
    """
    Blocking scan — builds ARP baseline then listens for spoofing events
    for *duration* seconds.  Returns ARPScanResult summary.
    """
    _cb  = progress_cb or (lambda m: None)
    _err = on_error    or (lambda m: None)
    _evt = on_event    or (lambda e: None)

    if not SCAPY_AVAILABLE:
        msg = (
            "Scapy not available — ARP spoof detection requires:\n"
            "  pip install scapy\n"
            "  Windows: Npcap from https://npcap.com (run as Administrator)"
        )
        _err(msg)
        result = ARPScanResult()
        result.plain_verdict = msg
        return result

    _cb("Building ARP baseline from current cache…")
    baseline = _build_baseline()
    _cb(f"Baseline: {len(baseline)} known IP→MAC mappings. Monitoring for spoofing…")

    events: list = []
    lock = threading.Lock()

    def _collect(evt: SpoofEvent):
        with lock:
            events.append(evt)
        _evt(evt)

    sniffer = ARPSniffer(
        baseline=baseline,
        gateway_ip=gateway_ip,
        on_event=_collect,
        on_error=_err,
        duration=duration,
        stop_event=stop_event,
    )
    sniffer.start()
    failure = "" if sniffer._sniffer is not None else "packet capture did not start"

    import time
    for i in range(0 if failure else duration):
        if stop_event and stop_event.is_set():
            _cb("ARP monitor cancelled.")
            break
        time.sleep(1)
        failure = capture_failure(sniffer._sniffer)
        if failure:
            _err(f"Packet capture did not start: {failure}")
            break
        remaining = duration - i - 1
        _cb(f"ARP monitor: {remaining}s remaining…")

    sniffer.stop()

    if failure:
        # Nothing was listened to: not "no spoofing" (RULE-SURF1).
        return ARPScanResult(
            baseline=baseline, error=failure,
            plain_verdict="ARP check could not run — packet capture did not start on this PC.")

    dual     = [e for e in events if e.event_type == "DUAL_CLAIM"]
    hijack   = [e for e in events if e.event_type == "GATEWAY_HIJACK"]
    takeover = [e for e in events if e.event_type == "IP_TAKEOVER"]
    flood    = [e for e in events if e.event_type == "GRAT_FLOOD"]
    clone    = [e for e in events if e.event_type == "MAC_CLONE"]

    if hijack:
        plain = (
            f"CRITICAL: Gateway MAC hijack detected! "
            + " | ".join(e.verdict for e in hijack[:2])
        )
    elif dual:
        plain = " | ".join(e.verdict for e in dual[:2])
    elif takeover:
        plain = (
            f"{len(takeover)} ARP spoofing event(s) detected. "
            + " | ".join(e.verdict for e in takeover[:2])
        )
    elif clone:
        plain = (
            f"{len(clone)} MAC clone/dual-claim event(s) detected. "
            + " | ".join(e.verdict for e in clone[:2])
        )
    elif flood:
        plain = (
            f"{len(flood)} device(s) sending gratuitous ARP floods — investigate."
        )
    else:
        plain = (
            f"No ARP spoofing detected. "
            f"Monitored {sniffer.packet_count} ARP packet(s) over {duration}s."
        )

    return ARPScanResult(
        events=events,
        baseline=baseline,
        total_arp_packets=sniffer.packet_count,
        plain_verdict=plain,
    )
