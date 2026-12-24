"""
arp_identity_triage — tell a harmless ARP owner change from a real MITM.

arp_monitor.ARPSniffer reports IP_TAKEOVER the moment a MAC other than the one
in this PC's ARP cache answers for an address. On a home network that is
usually not an attack:

  • ADDRESS_REASSIGNED — DHCP handed the address to a different device we
    already know, and the cache still held the previous holder. Measured on
    the reference network: 21 of 25 addresses have had 3+ different MACs.
  • IDENTITY_CHANGE_LIKELY — the same device came back with a new MAC
    (privacy/locally-administered MAC, factory reset, firmware update);
    smart TVs and phones do this routinely.

assess() scores one SpoofEvent against device history and returns an
ArpAssessment (classification, severity, confidence, reason codes). It never
softens a classic MITM signature — see _VETOES.

Architecture rules observed:
  • Pure Python — no PyQt6, no ui/ imports, no DB writes (ARCH RULE 1).
  • History is read through injected callables (TriageContext), so the module
    is testable without a MetricStore and never constructs one (ARCH RULE 2).
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Callable, FrozenSet, Iterable, List, Optional, Sequence, Tuple

from modules.device_classifier import is_randomized_mac

# An address that has had at least this many different MACs is a DHCP pool
# address that changes hands routinely.
IP_CHURN_POOL_MACS = 3

# The previous owner must not have been seen for this long before a new MAC
# counts as "the same device re-registering". known_device.last_seen only moves
# when a scan runs, so this is a weak signal on its own — never used without
# the vetoes and a second signal (privacy MAC or same vendor).
OWNER_STALE_SECONDS = 24 * 3600

_log = logging.getLogger("netsentinel.arp_triage")


@dataclass(frozen=True)
class DeviceFacts:
    """What the device inventory knows about one MAC."""
    known: bool
    last_seen: Optional[int] = None   # epoch seconds
    name: str = ""
    vendor: str = ""
    ip_count: int = 0                 # distinct IPs this MAC has used


@dataclass
class TriageContext:
    """Read-only history the triage consults. Every member is a callable so the
    caller decides where the data comes from (MetricStore in the app, dicts in
    tests)."""
    device_facts: Callable[[str], Optional[DeviceFacts]]
    ip_mac_count: Callable[[str], int]
    known_changes: FrozenSet[Tuple[str, str]] = frozenset()   # {(ip, mac)}
    vendor_of: Callable[[str], Optional[str]] = lambda _mac: None
    now: Callable[[], float] = time.time
    ips_of: Callable[[str], FrozenSet[str]] = lambda _mac: frozenset()   # IPs a MAC has had
    current_ip: Callable[[str], str] = lambda _mac: ""   # the IP the inventory has for a MAC


@dataclass
class ArpAssessment:
    classification: str          # MITM_SUSPECTED | UNCERTAIN | IDENTITY_CHANGE_LIKELY | ADDRESS_REASSIGNED
    severity: str                # INFO | WARNING | CRITICAL (AlertFired severity values)
    confidence: float
    reasons: List[str] = field(default_factory=list)
    suppressed: bool = False
    summary: str = ""


def _vetoes(event) -> List[str]:
    """Classic MITM signatures. Any one of them makes the event MITM_SUSPECTED
    whatever the history says, and a user mark cannot silence it."""
    vetoes: List[str] = []
    etype = event.event_type
    if etype == "GATEWAY_HIJACK":
        vetoes.append("VETO_gateway")
    if etype == "DUAL_CLAIM" or getattr(event, "concurrent_claim", False):
        vetoes.append("VETO_concurrent")
    if getattr(event, "attacker_other_ips", None) or (
            etype == "MAC_CLONE" and getattr(event, "related_takeover", False)):
        vetoes.append("VETO_multi_ip")
    if getattr(event, "flip_count", 0) >= 3:
        vetoes.append("VETO_flipflop")
    return vetoes


def assess(event, ctx: Optional[TriageContext],
           extra_vetoes: Sequence[str] = ()) -> ArpAssessment:
    """Classify one SpoofEvent. ``extra_vetoes`` carries MITM signatures that
    only a whole capture window can show (see assess_events())."""
    vetoes = _vetoes(event) + [v for v in extra_vetoes if v not in _vetoes(event)]
    if vetoes:
        return ArpAssessment("MITM_SUSPECTED", "CRITICAL", 0.9, vetoes,
                             summary=event.verdict)
    if event.event_type == "IP_TAKEOVER":
        return _assess_takeover(event, ctx)
    if event.event_type == "GRAT_FLOOD" and getattr(event, "self_announce", False):
        return ArpAssessment(
            "IDENTITY_CHANGE_LIKELY", "INFO", 0.7, ["self_announce"],
            summary=(f"{_name(event.attacker_mac, ctx)} keeps re-announcing its own "
                     f"address {event.attacker_ip}. Smart TVs and IoT devices do this "
                     "after waking or reconnecting — not an attack."),
        )
    if event.event_type == "MAC_CLONE":
        why = _second_address_reason(event, ctx)
        if why:
            return ArpAssessment(
                "IDENTITY_CHANGE_LIKELY", "INFO", 0.75, [why],
                summary=(f"{_name(event.attacker_mac, ctx)} answered for {event.attacker_ip} and "
                         f"{event.victim_ip}. No other device has used these addresses, so this is "
                         "one device with two of them (a new address from the router, a Wi-Fi "
                         "extender or a virtual machine) — not an attack."),
            )
    return ArpAssessment("UNCERTAIN", "WARNING", 0.5, [], summary=event.verdict)


def _second_address_reason(event, ctx: Optional[TriageContext]) -> str:
    """Why one MAC on two addresses is harmless, or "" when that is not known.

    A device that starts up answers on 169.254.x.x until the router gives it an address.
    Otherwise history decides: poisoning means answering for somebody else's address, so
    neither address may ever have belonged to another device."""
    ips = [event.attacker_ip or "", event.victim_ip or ""]
    if any(ip.startswith("169.254.") for ip in ips):
        return "link_local_start"
    facts = ctx.device_facts(event.attacker_mac) if ctx else None
    if facts and facts.known:
        own = ctx.ips_of(event.attacker_mac)
        if all(ctx.ip_mac_count(ip) - (ip in own) <= 0 for ip in ips):
            return "own_addresses"
    return ""


def _assess_takeover(event, ctx: Optional[TriageContext]) -> ArpAssessment:
    new_mac = (event.attacker_mac or "").lower()
    old_mac = (event.original_mac or "").lower()
    ip = event.victim_ip or event.attacker_ip

    reasons: List[str] = []
    new_facts = ctx.device_facts(new_mac) if ctx else None
    old_facts = ctx.device_facts(old_mac) if ctx else None

    if is_randomized_mac(new_mac):
        reasons.append("laa_new_mac")
    new_known = bool(new_facts and new_facts.known)
    old_known = bool(old_facts and old_facts.known)
    if new_known:
        reasons.append("new_mac_known")
    if old_known:
        reasons.append("owner_known")
    churn = ctx.ip_mac_count(ip) >= IP_CHURN_POOL_MACS if ctx else False
    if churn:
        reasons.append("ip_churn_pool")
    roams = bool(new_facts and new_facts.ip_count >= 2)
    if roams:
        reasons.append("new_mac_roams")
    stale = bool(old_facts and old_facts.last_seen is not None
                 and ctx is not None
                 and ctx.now() - old_facts.last_seen > OWNER_STALE_SECONDS)
    if stale:
        reasons.append("owner_stale")
    new_family = _vendor_family(new_mac, new_facts, ctx)
    if new_family is not None and new_family == _vendor_family(old_mac, old_facts, ctx):
        reasons.append("same_vendor")

    new_name, old_name = _name(new_mac, ctx), _name(old_mac, ctx)
    if ctx is not None and (ip, new_mac) in ctx.known_changes:
        reasons.append("user_marked")
        return ArpAssessment(
            "IDENTITY_CHANGE_LIKELY", "INFO", 0.95, reasons, suppressed=True,
            summary=f"You marked {new_name} at {ip} as a known device identity change.",
        )
    if new_known and old_known and (churn or roams):
        return ArpAssessment(
            "ADDRESS_REASSIGNED", "INFO", 0.85, reasons,
            summary=(f"{ip} now belongs to {new_name}; {old_name} held it before. "
                     "Your router handed the address to a different known device — "
                     "normal DHCP behaviour, not an attack."),
        )
    if old_known and stale and ("laa_new_mac" in reasons or "same_vendor" in reasons):
        days = int((ctx.now() - old_facts.last_seen) // 86400) if ctx and old_facts else 0
        return ArpAssessment(
            "IDENTITY_CHANGE_LIKELY", "INFO", 0.75, reasons,
            summary=(f"{ip} is now answered by {new_mac} instead of {old_name}, "
                     f"last seen {days} day(s) ago. This is most likely the same device "
                     "with a new MAC after a reset, update or privacy-MAC change — not an "
                     "attack. If you don't recognise it, check the Devices page."),
        )
    return ArpAssessment("UNCERTAIN", "WARNING", 0.5, reasons, summary=event.verdict)


def _name_the_right_one(event, ctx: Optional[TriageContext]) -> None:
    """Put the owner and the intruder of an attack the right way round.

    The sniffer calls the MAC that answers later the attacker. Once this PC's ARP cache is
    poisoned that is the real router, and the alert accused it. The device list knows who has
    the address, so when exactly one of the two is that device, the other one is the intruder."""
    new, old, ip = event.attacker_mac or "", event.original_mac or "", event.victim_ip
    if ctx is None or not new or not old:
        return
    owns_new, owns_old = ctx.current_ip(new) == ip, ctx.current_ip(old) == ip
    if owns_new == owns_old:
        return
    if owns_new:
        event.attacker_mac, event.original_mac = new, old = old, new
        if event.event_type == "GATEWAY_HIJACK":
            event.verdict = (
                f"GATEWAY HIJACK: {_name(new, ctx)} is answering for your router's address {ip}, "
                f"which belongs to {_name(old, ctx)}. All your traffic may be passing through "
                "this device. FIX: Find it in Devices and disconnect it.")
        elif event.event_type == "IP_TAKEOVER":
            event.verdict = (f"ARP SPOOF: {_name(new, ctx)} is claiming {ip}, which belongs to "
                             f"{_name(old, ctx)}. Classic MITM attack pattern.")
    if event.event_type == "DUAL_CLAIM":
        event.verdict += f" {ip} belongs to {_name(old, ctx)}, so look at {_name(new, ctx)} first."


def victim_of(event, ctx: Optional[TriageContext]) -> str:
    """The address an event is about: for one MAC on two addresses, the one that is not its own."""
    if event.event_type == "MAC_CLONE" and ctx is not None:
        own = ctx.current_ip(event.attacker_mac or "")
        for ip in (event.victim_ip, event.attacker_ip):
            if own and ip and ip != own:
                return ip
    return event.victim_ip or event.attacker_ip


def assess_events(events: Sequence, ctx: Optional[TriageContext]) -> List[ArpAssessment]:
    """Assess every event of one capture window, set ``event.assessment`` and log
    each decision. A DUAL_CLAIM for the same IP, or a MAC_CLONE by the same MAC,
    anywhere in the window vetoes a takeover that looked benign on its own."""
    dual_ips = {e.victim_ip for e in events if e.event_type == "DUAL_CLAIM"}
    clone_macs = {e.attacker_mac.lower() for e in events if e.event_type == "MAC_CLONE"}
    takeover_macs = {e.attacker_mac.lower() for e in events
                     if e.event_type in ("IP_TAKEOVER", "GATEWAY_HIJACK")}
    out: List[ArpAssessment] = []
    for evt in events:
        extra: List[str] = []
        mac = (evt.attacker_mac or "").lower()
        if evt.event_type == "IP_TAKEOVER":
            if evt.victim_ip in dual_ips:
                extra.append("VETO_concurrent")
            if mac in clone_macs:
                extra.append("VETO_multi_ip")
        elif evt.event_type == "MAC_CLONE" and mac in takeover_macs:
            extra.append("VETO_multi_ip")
        a = assess(evt, ctx, extra)
        if a.classification == "MITM_SUSPECTED":
            _name_the_right_one(evt, ctx)
            a.summary = evt.verdict
        evt.assessment = a
        _log.info(
            "ARP triage %s severity=%s confidence=%.2f type=%s ip=%s new_mac=%s "
            "old_mac=%s suppressed=%s reasons=[%s]",
            a.classification, a.severity, a.confidence, evt.event_type,
            evt.victim_ip or evt.attacker_ip, evt.attacker_mac, evt.original_mac,
            a.suppressed, ", ".join(a.reasons),
        )
        out.append(a)
    return out


def _name(mac: str, ctx: Optional[TriageContext]) -> str:
    """"Galaxy-Tab-A8 (ce:61:…)" when the inventory names the MAC, else the MAC."""
    facts = ctx.device_facts((mac or "").lower()) if ctx else None
    if facts and facts.name:
        return f"{facts.name} ({mac})"
    return mac


def _vendor_family(mac: str, facts: Optional[DeviceFacts], ctx: Optional[TriageContext]) -> Optional[str]:
    """First word of the vendor name, lower-case ("Samsung Electronics Co.,Ltd"
    and "SAMSUNG ELECTRO-MECHANICS" are both "samsung"). None when unknown."""
    names = [ctx.vendor_of(mac) if ctx else None, facts.vendor if facts else None]
    for name in names:
        word = re.split(r"[^0-9a-z]+", (name or "").lower().strip())[0]
        if word and word != "unknown":
            return word
    return None


def context_from_store(store, known_changes: Iterable[dict] = (),
                       now: Callable[[], float] = time.time) -> TriageContext:
    """Build a TriageContext from MetricStore's public reads, snapshotting the
    inventory once so one capture window costs one table read.
    ``known_changes`` is the saved list of {"ip", "mac"} marks."""
    devices = store.get_known_devices()   # {mac: KnownDevice}
    by_mac = {mac.lower(): dev for mac, dev in devices.items()}

    def _facts(mac: str) -> Optional[DeviceFacts]:
        mac = (mac or "").lower()
        dev = by_mac.get(mac)
        if dev is None:
            return None
        return DeviceFacts(
            known=True,
            last_seen=dev.last_seen,
            name=dev.custom_name or dev.hostname or "",
            vendor=dev.vendor or "",
            ip_count=len(store.get_ip_history(mac)),
        )

    def _vendor(mac: str) -> Optional[str]:
        try:
            from modules.mac_lookup import lookup_vendor
            return lookup_vendor(mac, allow_online=False)   # never a network call here
        except Exception:
            _log.debug("offline vendor lookup failed for %s", mac, exc_info=True)
            return None   # unknown vendor just drops the same_vendor signal

    marks = frozenset(
        (str(m.get("ip", "")), str(m.get("mac", "")).lower())
        for m in known_changes if isinstance(m, dict)
    )
    return TriageContext(device_facts=_facts, ip_mac_count=store.count_macs_at_ip,
                         known_changes=marks, vendor_of=_vendor, now=now,
                         current_ip=lambda mac: getattr(by_mac.get((mac or "").lower()), "ip", "") or "",
                         ips_of=lambda mac: frozenset(r["ip"] for r in store.get_ip_history(mac)))


def actionable_events(events: Sequence) -> List:
    """Events that still need the user after triage: everything except Info
    verdicts and user-marked pairs. An event never triaged (no AlertEngine)
    counts as actionable — unknown is not harmless."""
    out = []
    for evt in events:
        a = getattr(evt, "assessment", None)
        if a is None or not (a.suppressed or a.severity == "INFO"):
            out.append(evt)
    return out


def window_verdict(events: Sequence, fallback: str) -> str:
    """One-line verdict for a capture window. ``fallback`` is arp_monitor's own
    plain_verdict, kept whenever anything is actionable or nothing happened."""
    if not events or actionable_events(events):
        return fallback
    harmless = len(events)
    return (f"No ARP spoofing detected. {harmless} harmless address change(s) seen — "
            "a device re-registering or a DHCP reassignment (shown as Info rows).")
