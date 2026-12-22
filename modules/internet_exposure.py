"""
Internet Exposure Check — determines whether services on local devices
are reachable from the public internet.

Two-stage approach:
  Stage 1 (passive): Query UPnP/IGD port mappings from the router to find
    any ports forwarded to LAN devices.  These are definitively internet-exposed.

  Stage 2 (passive): Fetch the public WAN IP and compare it with the router's own
    internet-side address: a private or shared one there means carrier-grade NAT or a
    second router, so nothing forwarded on this router is reachable from outside.

Forwards that the user made by hand are often not in the UPnP list; the verdict says so.

Result: each host is tagged with:
  exposed_ports    — list of ports confirmed reachable from internet (via UPnP mapping)
  wan_ip           — public WAN IP address
  cgnat            — True if behind carrier-grade NAT (no true public IP)
  risk             — "HIGH" | "MEDIUM" | "LOW"

No active probes are sent to external servers against the target —
the only external contact is fetching the public IP (ipinfo.io/ip or
api.ipify.org, one request, same as any browser).

UPnP discovery is LAN-local only (SSDP multicast — 239.255.255.250:1900).
"""

from __future__ import annotations

import logging
import re
import socket
import time
from dataclasses import dataclass, field
from typing import Callable, List, Optional
from modules.error_text import reason as _reason
from urllib.request import urlopen, Request

_log = logging.getLogger(__name__)

# Timeout for each network probe
_TIMEOUT = 4.0
_MAX_MAPPINGS = 200   # safety cap on the router's forwarding list

# UPnP SSDP multicast details
_SSDP_ADDR = "239.255.255.250"
_SSDP_PORT = 1900
_SSDP_MX   = 2   # seconds to wait for responses


# ── Data classes ──────────────────────────────────────────────────────────────

@dataclass
class UPnPMapping:
    """A single port-forwarding entry returned by the router's IGD."""
    external_port: int
    internal_ip:   str
    internal_port: int
    protocol:      str   # "TCP" | "UDP"
    description:   str = ""
    enabled:       bool = True


@dataclass
class ExposureResult:
    wan_ip:         str = ""
    cgnat:          bool = False
    upnp_available: bool = False
    upnp_mappings:  List[UPnPMapping] = field(default_factory=list)
    error:          str = ""
    not_testable:        bool = False
    not_testable_reason: str = ""
    router_ip:      str = ""   # the router's own internet-side address, as it reports it
    list_error:     str = ""   # the router answered, but its forwarding list could not be read

    # Per-device exposure summary
    # device_ip → list of exposed ports
    exposed: dict = field(default_factory=dict)

    @property
    def total_exposed_ports(self) -> int:
        return sum(len(v) for v in self.exposed.values())

    @property
    def risk(self) -> str:
        if self.cgnat:
            return "LOW"
        if self.total_exposed_ports == 0:
            return "LOW"
        # High-risk ports exposed
        high_risk = {21, 22, 23, 80, 443, 445, 1883, 3389, 5900, 7547, 8080, 8443}
        # The port on the device says what is behind it: 2222 on the internet side is still SSH.
        for m in self.upnp_mappings:
            if m.enabled and m.protocol != "UDP" and high_risk & {m.external_port, m.internal_port}:
                return "HIGH"
        return "MEDIUM"

    @property
    def plain_verdict(self) -> str:
        if self.error:
            return f"⚠ Exposure check failed: {self.error}"
        if self.not_testable:
            return f"⚠ Could not test — {self.not_testable_reason}"
        if self.cgnat:
            return (
                f"✅  Your router has the address {self.router_ip or self.wan_ip} on its internet side, "
                f"while the internet sees {self.wan_ip}: your provider, or a second router, sits in "
                "between. Port forwards on this router alone cannot be reached from the internet."
            )
        if self.list_error:
            return f"⚠ Could not test — {self.list_error}"
        if self.total_exposed_ports == 0:
            if not self.upnp_available:
                return (
                    f"✅  WAN IP: {self.wan_ip} — your router does not offer UPnP, so no program can "
                    "open ports by itself. Port forwards you set up by hand are not visible here: "
                    "check the port forwarding page of your router."
                )
            return (
                f"✅  WAN IP: {self.wan_ip} — no program has opened a port through UPnP. "
                "Port forwards you set up by hand may not be listed here: check the port "
                "forwarding page of your router."
            )
        device_list = ", ".join(
            f"{ip} ({len(ports)} port(s))" for ip, ports in self.exposed.items()
        )
        return (
            f"⚠  WAN IP: {self.wan_ip} — {self.total_exposed_ports} port(s) "
            f"forwarded to: {device_list}. Anyone on the internet can reach them while the "
            "device is on."
        )


# ── Public WAN IP ─────────────────────────────────────────────────────────────

_RFC1918 = re.compile(
    r"^(10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|192\.168\.\d+\.\d+)$"
)
_CGNAT   = re.compile(r"^100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d+\.\d+$")


def _behind_other_nat(router_ip: str) -> bool:
    """True when the router's internet-side address is itself a private or shared one."""
    return bool(_CGNAT.match(router_ip) or _RFC1918.match(router_ip))


def _get_wan_ip() -> tuple[str, bool]:
    """
    Fetch public WAN IP from a lightweight public API.
    Returns (ip_str, is_cgnat).  Falls back gracefully on network error.
    """
    from modules.probe_settings import load_probe_settings
    for url in load_probe_settings().public_ip_urls:
        try:
            req = Request(url, headers={"User-Agent": "NetSentinel/3.0"})
            with urlopen(req, timeout=_TIMEOUT) as resp:
                ip = resp.read(64).decode("utf-8").strip()
                if re.match(r"^\d+\.\d+\.\d+\.\d+$", ip):
                    return ip, bool(_CGNAT.match(ip))
        except Exception:
            continue
    return "", False


# ── UPnP / IGD discovery ──────────────────────────────────────────────────────

_SSDP_DISCOVER = (
    "M-SEARCH * HTTP/1.1\r\n"
    "HOST: 239.255.255.250:1900\r\n"
    'MAN: "ssdp:discover"\r\n'
    "MX: 2\r\n"
    "ST: {st}\r\n"
    "\r\n"
)

# A router answers only for what it is: PPPoE lines have WANPPPConnection and no
# WANIPConnection, and newer routers may announce version 2 only.
_SSDP_TARGETS = (
    "urn:schemas-upnp-org:service:WANIPConnection:1",
    "urn:schemas-upnp-org:service:WANIPConnection:2",
    "urn:schemas-upnp-org:service:WANPPPConnection:1",
    "urn:schemas-upnp-org:device:InternetGatewayDevice:1",
)


def _ssdp_discover(timeout: float = 3.0) -> list[str]:
    """
    Send an SSDP M-SEARCH and return a list of location URLs for UPnP IGDs.
    """
    locations: list[str] = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.settimeout(timeout)
        for target in _SSDP_TARGETS:
            sock.sendto(_SSDP_DISCOVER.format(st=target).encode(), (_SSDP_ADDR, _SSDP_PORT))

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                data, _ = sock.recvfrom(4096)
                text = data.decode("utf-8", errors="replace")
                for line in text.splitlines():
                    if line.strip().upper().startswith("LOCATION:"):
                        loc = line.split(":", 1)[1].strip()
                        if loc not in locations:
                            locations.append(loc)
            except socket.timeout:
                break
            except Exception:
                break
    return locations


class _ListEnd(Exception):
    """The router said there is no entry at this index: the list is complete."""


def _soap(control_url: str, service: str, action: str, args: str = "") -> dict:
    """Call one IGD action and return {argument: text}. Raises _ListEnd for "no such entry"
    (UPnP error 713, or 714 from some routers), anything else when the call failed."""
    import xml.etree.ElementTree as ET
    from urllib.error import HTTPError
    body = (
        '<?xml version="1.0"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
        's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
        f'<s:Body><u:{action} xmlns:u="{service}">{args}</u:{action}></s:Body></s:Envelope>'
    )
    req = Request(control_url, data=body.encode(), headers={
        "Content-Type": "text/xml; charset=utf-8",
        "SOAPAction": f'"{service}#{action}"',
        "User-Agent": "NetSentinel/3.0",
    })
    try:
        with urlopen(req, timeout=_TIMEOUT) as resp:
            root = ET.fromstring(resp.read())
    except HTTPError as exc:
        if re.search(rb"<errorCode>\s*71[34]\s*</errorCode>", exc.read(65536)):
            raise _ListEnd from exc
        raise
    return {el.tag.split("}")[-1]: (el.text or "").strip() for el in root.iter()}


def _read_igd(location_url: str) -> tuple[str, str, list[UPnPMapping], str]:
    """Return (control_url, router's internet-side address, mappings, error). ``error`` is
    set when the router has the service but its list could not be read to the end."""
    import xml.etree.ElementTree as ET
    from urllib.parse import urljoin

    try:
        with urlopen(location_url, timeout=_TIMEOUT) as resp:
            root = ET.fromstring(resp.read())
    except Exception:
        _log.debug("UPnP description %s not readable", location_url, exc_info=True)
        return "", "", [], ""

    services = []
    for svc in root.iter():
        if svc.tag.split("}")[-1] != "service":
            continue
        fields = {el.tag.split("}")[-1]: (el.text or "").strip() for el in svc}
        kind = fields.get("serviceType", "")
        if ("WANIPConnection" in kind or "WANPPPConnection" in kind) and fields.get("controlURL"):
            services.append((kind, urljoin(location_url, fields["controlURL"])))

    # A router can list both kinds and use one: the one with an address is in use.
    control_url = service = external = ""
    for kind, url in services:
        try:
            address = _soap(url, kind, "GetExternalIPAddress").get("NewExternalIPAddress", "")
        except Exception:
            _log.debug("UPnP external address not readable from %s", url, exc_info=True)
            address = ""
        if not control_url or (address not in ("", "0.0.0.0") and not external):
            control_url, service = url, kind
            external = address if address != "0.0.0.0" else ""
    if not control_url:
        return "", "", [], ""

    mappings: list[UPnPMapping] = []
    for idx in range(_MAX_MAPPINGS):
        try:
            entry = _soap(control_url, service, "GetGenericPortMappingEntry",
                          f"<NewPortMappingIndex>{idx}</NewPortMappingIndex>")
            if not entry.get("NewExternalPort"):
                break
            ext_port = int(entry["NewExternalPort"])
            mappings.append(UPnPMapping(
                external_port=ext_port,
                internal_ip=entry.get("NewInternalClient", ""),
                internal_port=int(entry.get("NewInternalPort") or ext_port),
                protocol=entry.get("NewProtocol", "").upper(),
                description=entry.get("NewPortMappingDescription", ""),
                enabled=entry.get("NewEnabled") != "0",
            ))
        except _ListEnd:
            break
        except Exception:
            _log.debug("UPnP mapping %d not readable from %s", idx, control_url, exc_info=True)
            if mappings:
                break   # several routers end the list with a plain error
            return control_url, external, [], (
                "your router offers UPnP but did not let NetSentinel read which ports are open. "
                "Check the UPnP and port forwarding pages of your router."
            )
    return control_url, external, mappings, ""


# ── Main entry point ──────────────────────────────────────────────────────────

def check_exposure(
    progress_cb: Optional[Callable[[str], None]] = None,
) -> ExposureResult:
    """
    Run a full internet-exposure check.

    Returns an ExposureResult with WAN IP, CGNAT flag, and all UPnP
    port-forwarding rules.
    """
    _cb = progress_cb or (lambda m: None)
    result = ExposureResult()

    # Stage 1: WAN IP
    _cb("Fetching public WAN IP…")
    wan_ip, cgnat = _get_wan_ip()
    result.wan_ip = wan_ip
    result.cgnat  = cgnat
    if wan_ip:
        if cgnat:
            _cb(f"WAN IP: {wan_ip} (carrier-grade NAT — devices not directly reachable)")
        else:
            _cb(f"WAN IP: {wan_ip}")
    else:
        result.not_testable = True
        result.not_testable_reason = (
            "Could not determine the public WAN IP address (offline, or a firewall/VPN is "
            "blocking the outbound lookup). Internet-exposure cannot be confirmed without it."
        )
        _cb("Could not determine WAN IP (offline or API unavailable)")

    # Stage 2: UPnP discovery
    _cb("Scanning LAN for UPnP/IGD routers (SSDP)…")
    try:
        locations = _ssdp_discover(timeout=_SSDP_MX + 0.5)
    except Exception as exc:
        result.error = f"The search for your router's port-forwarding service failed. {_reason(exc)}"
        return result

    if not locations:
        _cb("No UPnP-capable router found on LAN.")
        return result

    _cb(f"Found {len(locations)} UPnP device(s) — fetching port mappings…")

    # One router answers for several names, so the same list can come back more than once.
    all_mappings: list[UPnPMapping] = []
    seen_urls: set[str] = set()
    for loc in locations:
        control_url, router_ip, mappings, list_error = _read_igd(loc)
        if not control_url or control_url in seen_urls:
            continue
        seen_urls.add(control_url)
        result.router_ip = result.router_ip or router_ip
        result.list_error = result.list_error or list_error
        all_mappings.extend(m for m in mappings if m not in all_mappings)
    result.upnp_available = bool(seen_urls)   # a TV or speaker that answered is no router
    if all_mappings:
        result.list_error = ""

    result.upnp_mappings = all_mappings

    # The router's own address decides who shares: a web service only ever sees the public
    # one, so asking it alone could never find carrier-grade NAT.
    if result.router_ip and _behind_other_nat(result.router_ip):
        result.cgnat = True
    if result.list_error and not result.cgnat and not result.not_testable:
        result.not_testable = True
        result.not_testable_reason = result.list_error

    # Build per-device exposure map
    for m in all_mappings:
        if not m.enabled:
            continue
        ip = m.internal_ip
        if ip not in result.exposed:
            result.exposed[ip] = []
        if m.external_port not in result.exposed[ip]:   # one port, TCP and UDP
            result.exposed[ip].append(m.external_port)

    _cb(result.plain_verdict)
    return result
