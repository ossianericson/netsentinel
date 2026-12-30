"""
Module 10 — Rogue DHCP Server Detector

Sends a DHCPDISCOVER broadcast and collects all DHCPOFFER replies.
A rogue DHCP server is one that this PC did not get its own address from and that
hands out another gateway: new devices then send their traffic through it. A second
server that names the same gateway is mentioned, not called rogue: two on purpose
(a Pi-hole beside the router, a standby pair) is common.

Listening needs a driver or a right (modules/capture.py). Without it the result says so.
"""

import ipaddress
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from modules.capture import Capture
from modules.utils_net import capture_failure

# DHCP options by number (RFC 2132)
_ROUTER, _DNS, _LEASE_TIME, _SERVER_ID = 3, 6, 51, 54
_DISCOVER, _OFFER, _REQUEST = 1, 2, 3


# ── Data classes ──────────────────────────────────────────────────────────────

@dataclass
class DHCPOffer:
    server_ip: str          # DHCP server that sent this offer
    server_mac: str
    offered_ip: str         # IP offered to the client
    gateway: str            # router option in the offer
    dns_servers: List[str] = field(default_factory=list)
    lease_time: int = 0     # seconds
    is_rogue: bool = False
    verdict: str = ""
    is_extra: bool = False  # not the expected server, but names the same gateway


@dataclass
class DHCPScanResult:
    offers: List[DHCPOffer] = field(default_factory=list)
    legitimate_server: str = ""   # IP of the expected / first-seen DHCP server
    plain_verdict: str = ""
    error: str = ""               # the capture could not run: no answer to give
    # MAC → DhcpFingerprint gathered from client DHCP packets during the scan window
    fingerprints: Dict[str, "DhcpFingerprint"] = field(default_factory=dict)  # type: ignore[name-defined]


# ── What this PC uses, and what an offer says ─────────────────────────────────

def expected_network() -> Tuple[Optional[str], Optional[str]]:
    """(DHCP server, gateway) that this PC uses now; the gateway stands in for the server
    when this PC has a fixed address. None where it cannot be read."""
    from modules.utils_net import get_dhcp_info, get_network_info
    gateway = get_network_info().get("gateway") or None
    info = get_dhcp_info()
    server = info.get("dhcp_server") if info.get("dhcp_enabled") is not False else ""
    return server or gateway, gateway


def _addresses(value: bytes) -> List[str]:
    """The IPv4 addresses that an option lists."""
    return [str(ipaddress.IPv4Address(value[i:i + 4])) for i in range(0, len(value) - 3, 4)]


# ── Sniffer / scanner ─────────────────────────────────────────────────────────

class DHCPDetector:
    def __init__(
        self,
        on_offer: Callable[["DHCPOffer"], None],
        on_error: Callable[[str], None],
        known_server_ip: Optional[str] = None,
        timeout: int = 10,
        stop_event: Optional[threading.Event] = None,
        known_gateway: Optional[str] = None,
    ):
        self.known_gateway  = known_gateway
        self.on_offer       = on_offer
        self.on_error       = on_error
        self.known_server   = known_server_ip
        self.timeout        = timeout
        self.stop_event     = stop_event or threading.Event()
        self._sniffer: Optional[Capture] = None
        self._seen_servers: set = set()
        self._fingerprints: dict = {}   # mac → DhcpFingerprint from client packets

    def _handle(self, fact: list) -> None:
        """One DHCP packet: [sender MAC, sender address, message, offered address, {option: hex}]"""
        try:
            sender_mac, sender_ip, msg_type, offered_ip, raw = fact
            dhcp_opts = {int(number): bytes.fromhex(value) for number, value in raw.items()}

            # ── Client packets: harvest VCI (option 60) + hostname (option 12) ──
            # DHCPDISCOVER and DHCPREQUEST come from clients and carry the vendor class
            # identifier and self-reported hostname. Our own question is left out by nethelper.
            if msg_type in (_DISCOVER, _REQUEST):
                try:
                    from modules.dhcp_fingerprint import fingerprint_from_options
                    fp = fingerprint_from_options(dhcp_opts)
                    if fp.confidence or fp.hostname:
                        self._fingerprints[sender_mac] = fp
                except Exception:
                    pass  # non-fatal — fingerprinting is best-effort

            if msg_type != _OFFER:
                return

            # The server names itself in option 54. Behind a relay the packet comes from the
            # relay's address, which is not the server that this PC knows.
            server_ip = (_addresses(dhcp_opts.get(_SERVER_ID, b"")) or [sender_ip])[0]
            server_mac = sender_mac
            gateway = (_addresses(dhcp_opts.get(_ROUTER, b"")) or [""])[0]
            dns_servers = _addresses(dhcp_opts.get(_DNS, b""))
            lease = int.from_bytes(dhcp_opts.get(_LEASE_TIME, b""), "big")

            if server_ip in self._seen_servers:
                return   # already reported this server
            unexpected = bool(self.known_server and server_ip != self.known_server)
            is_extra = unexpected and bool(self.known_gateway) and gateway == self.known_gateway
            is_rogue = unexpected and not is_extra

            if is_rogue:
                verdict = (
                    f"ROGUE DHCP SERVER: {server_ip} ({server_mac}) is offering IP "
                    f"{offered_ip} with gateway {gateway}. "
                    f"Expected server was {self.known_server}. "
                    "This server can redirect ALL your traffic through any gateway it names. "
                    "FIX: Identify and disconnect this device immediately."
                )
            elif is_extra:
                verdict = (
                    f"SECOND DHCP SERVER: {server_ip} ({server_mac}) also hands out addresses, with "
                    f"your own gateway {gateway}. Fine if you set up two on purpose; otherwise turn "
                    "one of them off, or two devices can end up with the same address."
                )
            else:
                verdict = (
                    f"DHCP server {server_ip} ({server_mac}) — "
                    f"offering {offered_ip}, gateway {gateway}, "
                    f"DNS {', '.join(dns_servers) if dns_servers else 'none'}, "
                    f"lease {lease}s."
                )

            self._seen_servers.add(server_ip)
            offer = DHCPOffer(
                server_ip=server_ip,
                server_mac=server_mac,
                offered_ip=offered_ip,
                gateway=gateway,
                dns_servers=dns_servers,
                lease_time=lease,
                is_rogue=is_rogue,
                is_extra=is_extra,
                verdict=verdict,
            )
            self.on_offer(offer)
        except Exception:
            pass  # non-fatal

    def run(self):
        """Listen, and ask for an address in the name of a device that does not exist, so that no
        lease of a real one changes."""
        self._sniffer = Capture("dhcp", self._handle, ask=True)
        self._sniffer.start()

    def stop(self):
        if self._sniffer:
            self._sniffer.stop()

    @property
    def fingerprints(self) -> dict:
        """Return the collected {mac: DhcpFingerprint} dict (snapshot, not live)."""
        return dict(self._fingerprints)


# ── Public scan entry point ───────────────────────────────────────────────────

def scan(
    known_dhcp_server: Optional[str] = None,
    on_offer: Optional[Callable[["DHCPOffer"], None]] = None,
    on_error: Optional[Callable[[str], None]] = None,
    duration: int = 10,
    progress_cb: Optional[Callable[[str], None]] = None,
    stop_event: Optional[threading.Event] = None,
    known_gateway: Optional[str] = None,
) -> DHCPScanResult:
    """
    Sends a DHCPDISCOVER and collects all DHCPOFFER replies for *duration* seconds.
    Returns DHCPScanResult.
    """
    _cb  = progress_cb or (lambda m: None)
    _err = on_error    or (lambda m: None)
    _off = on_offer    or (lambda o: None)

    offers: List[DHCPOffer] = []
    lock = threading.Lock()
    failure = ""

    def _note_error(msg: str) -> None:
        nonlocal failure
        failure = failure or msg
        _err(msg)

    def _collect(offer: DHCPOffer):
        with lock:
            offers.append(offer)
        _off(offer)

    _cb("Sending DHCPDISCOVER broadcast…")
    detector = DHCPDetector(
        on_offer=_collect,
        on_error=_note_error,
        known_server_ip=known_dhcp_server,
        known_gateway=known_gateway,
        timeout=duration,
        stop_event=stop_event,
    )
    detector.run()

    for i in range(duration):
        if stop_event and stop_event.is_set():
            _cb("DHCP scan cancelled.")
            break
        time.sleep(1)
        problem = capture_failure(detector._sniffer)
        if problem:
            _note_error(f"Packet capture did not start: {problem}")
            break
        _cb(f"DHCP scan: waiting {duration - i - 1}s for replies…")

    detector.stop()

    # Populate fingerprint cache from client packets captured during the scan window
    fingerprints: dict = detector.fingerprints
    try:
        from modules.dhcp_fingerprint import update_cache as _upd_cache
        _upd_cache(fingerprints)
    except Exception:
        pass  # non-fatal

    rogues = [o for o in offers if o.is_rogue]
    if failure:
        # Nothing was listened to: not "no offers" (RULE-SURF1).
        plain = "DHCP check could not run — packet capture did not start on this PC."
    elif rogues:
        plain = (
            f"🔴 CRITICAL: {len(rogues)} rogue DHCP server(s) detected! "
            + " | ".join(r.verdict for r in rogues[:2])
        )
    elif len(offers) > 1:
        plain = (
            f"🟡 {len(offers)} DHCP servers responded — only one is expected. "
            "Check for an unauthorised server."
        )
        extra = [o.verdict for o in offers if o.is_extra]
        if extra:
            plain = "🟡 " + " | ".join(extra[:2])
    elif offers and offers[0].is_extra:
        plain = "🟡 " + offers[0].verdict
    elif offers:
        plain = (
            f"✅ Single DHCP server {offers[0].server_ip} ({offers[0].server_mac}). "
            f"Gateway: {offers[0].gateway}."
        )
    else:
        plain = ("No DHCP server answered. That is normal when all addresses are set by hand; "
                 "otherwise run the check again, because an answer can get lost.")

    return DHCPScanResult(
        offers=offers,
        legitimate_server=offers[0].server_ip if offers else "",
        plain_verdict=plain,
        fingerprints=fingerprints,
        error=failure,
    )
