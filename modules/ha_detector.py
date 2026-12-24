"""
Home Automation Detector — identifies HA devices on the local network
using port-based probing and OUI prefix matching.

Detects:
  home_assistant   — port 8123 / 8124
  hue_bridge       — OUI 00:17:88 / EC:B5:FA
  mqtt_broker      — port 1883 / 8883 (Mosquitto, etc.)
  sonos            — OUI, or port 1400
  shelly           — port 80, /shelly answers with firmware details
  smart TV         — port 8001 Samsung API, 55000 (Samsung), 1925 (Philips TV)
  chromecast       — port 8009
  node_red         — port 1880
  synology         — port 8001 (Synology Router Manager)
  ring, google_nest, smartthings — OUI-based

An OUI is listed only when IEEE assigns it to the maker AND that maker's products under it
are home-automation devices. A shared one names the wrong device: Apple's prefix is on every
MacBook and iPhone, Espressif's on most smart plugs of any brand
(tests/test_oui_data_matches_ieee.py).

Usage::

    from modules.ha_detector import scan
    results = scan(["192.168.1.1", "192.168.1.42"], progress_cb=print)
    for r in results:
        print(r.ip, r.ha_type, r.confidence)
"""

from __future__ import annotations

import urllib.request
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

from modules.utils_net import parallel_map, tcp_probe


# ── Detection result ─────────────────────────────────────────────────────────

@dataclass
class HaMatch:
    ip:         str
    mac:        Optional[str]
    ha_type:    str
    confidence: str          # "high" | "medium" | "low"
    detail:     Optional[str]
    label:      str          # human-readable label shown in UI
    answered:   bool = False # True when the device itself replied (not just an OUI match)


# ── OUI → HA type mapping ─────────────────────────────────────────────────────
# OUIs in lowercase colon format, 8 chars

_OUI_SIGNATURES: Dict[str, dict] = {
    # Philips Hue
    "00:17:88": {"ha_type": "hue_bridge",    "confidence": "high",   "label": "Philips Hue Bridge"},
    "ec:b5:fa": {"ha_type": "hue_bridge",    "confidence": "high",   "label": "Philips Hue Bridge"},
    # Sonos
    "78:28:ca": {"ha_type": "sonos",         "confidence": "high",   "label": "Sonos Speaker"},
    "94:9f:3e": {"ha_type": "sonos",         "confidence": "high",   "label": "Sonos Speaker"},
    "b8:e9:37": {"ha_type": "sonos",         "confidence": "high",   "label": "Sonos Speaker"},
    "5c:aa:fd": {"ha_type": "sonos",         "confidence": "high",   "label": "Sonos Speaker"},
    "48:a6:b8": {"ha_type": "sonos",         "confidence": "high",   "label": "Sonos Speaker"},
    # Ring
    "b0:09:da": {"ha_type": "ring",          "confidence": "high",   "label": "Ring Doorbell/Camera"},
    # Nest / Google Home
    "18:b4:30": {"ha_type": "google_nest",   "confidence": "medium", "label": "Google Nest device"},
    "64:16:66": {"ha_type": "google_nest",   "confidence": "medium", "label": "Google Nest device"},
    "f4:f5:d8": {"ha_type": "google_nest",   "confidence": "medium", "label": "Google Home, Nest or Chromecast"},
    # Samsung SmartThings
    "d0:52:a8": {"ha_type": "smartthings",   "confidence": "medium", "label": "Samsung SmartThings"},
}

# ── Port-based signatures ─────────────────────────────────────────────────────

@dataclass
class _PortSig:
    port:       int
    ha_type:    str
    confidence: str
    label:      str
    # Optional URL path to fetch and check against (None = open port is enough)
    probe_path: Optional[str] = None
    probe_text: Optional[str] = None   # substring that must appear in response
    # Many products use this port: report nothing unless the response confirms it
    confirmed_only: bool = False

_PORT_SIGNATURES: List[_PortSig] = [
    _PortSig(8123, "home_assistant", "high",   "Home Assistant",    "/",          "Home Assistant"),
    _PortSig(8124, "home_assistant", "high",   "Home Assistant",    "/",          "Home Assistant"),
    _PortSig(1883, "mqtt_broker",    "high",   "MQTT Broker",       None,         None),
    _PortSig(8883, "mqtt_broker",    "high",   "MQTT Broker (TLS)", None,         None),
    _PortSig(1400, "sonos",          "high",   "Sonos Speaker",     "/xml/device_description.xml", "Sonos"),
    _PortSig(80,   "shelly",         "high",   "Shelly Smart Device", "/shelly",  '"fw', True),
    # Samsung TVs answer on Synology's port, so ask for the TV's own reply first; an open
    # port alone is only a hint (low).
    _PortSig(8001, "samsung_tv",     "high",   "Samsung Smart TV",  "/api/v2/",   "samsung", True),
    _PortSig(8001, "synology",       "low",    "Synology Router",   None,         None),
    _PortSig(1880, "node_red",       "medium", "Node-RED",          "/",          "Node-RED"),
    _PortSig(8009, "chromecast",     "high",   "Chromecast",        None,         None),
    _PortSig(55000, "samsung_tv",    "high",   "Samsung Smart TV",  None,         None),
    _PortSig(1925, "philips_tv",     "medium", "Philips Smart TV",  None,         None),
]

# Category mapping: ha_type → known_device.category value
_TYPE_TO_CATEGORY: Dict[str, str] = {
    "home_assistant":  "smart_hub",
    "hue_bridge":      "lighting",
    "mqtt_broker":     "smart_hub",
    "sonos":           "media_player",
    "apple_homepod":   "media_player",
    "eero":            "home_automation",
    "ring":            "security",
    "nest_thermostat": "thermostat",
    "google_nest":     "smart_hub",
    "shelly":          "smart_plug",
    "smartthings":     "smart_hub",
    "synology":        "home_automation",
    "node_red":        "smart_hub",
    "chromecast":      "media_player",
    "samsung_tv":      "smart_tv",
    "philips_tv":      "smart_tv",
}

HA_TYPE_LABELS: Dict[str, str] = {
    k: s["label"] for k, s in _OUI_SIGNATURES.items()
} | {sig.ha_type: sig.label for sig in _PORT_SIGNATURES}


def ha_category(ha_type: str) -> str:
    """Map a ha_type string to a known_device.category value."""
    return _TYPE_TO_CATEGORY.get(ha_type, "home_automation")


# ── OUI lookup helper ─────────────────────────────────────────────────────────

def _oui_match(mac: Optional[str]) -> Optional[dict]:
    if not mac:
        return None
    oui = mac.lower()[:8]
    return _OUI_SIGNATURES.get(oui)


# ── TCP port probe ────────────────────────────────────────────────────────────

def _tcp_open(ip: str, port: int, timeout: float = 1.5) -> bool:
    ok, _, _ = tcp_probe(ip, port, timeout)
    return ok


def _http_probe(ip: str, port: int, path: str, timeout: float = 2.5) -> Optional[str]:
    """
    Fetch http://ip:port/path and return response text (≤4KB).
    Returns None on any error.
    """
    url = f"http://{ip}:{port}{path}"
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "NetSentinel/1.0"}
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read(4096).decode("utf-8", errors="replace")
    except Exception:
        return None


# ── Main scan function ────────────────────────────────────────────────────────

def scan(
    hosts: List[dict],
    progress_cb: Optional[Callable[[str], None]] = None,
    port_timeout: float = 1.5,
    http_timeout: float = 3.0,
) -> List[HaMatch]:
    """
    Scan a list of host dicts (keys: ip, mac) for HA device signatures.

    Returns a list of HaMatch objects for every detected HA device.
    A host may produce multiple matches (e.g. MQTT broker on Home Assistant).

    Parameters
    ----------
    hosts : list[dict]
        Each dict must have at least "ip". Optional "mac" key.
    progress_cb : callable | None
        Called with a status string at key milestones.
    port_timeout : float
        TCP connect timeout per port.
    http_timeout : float
        HTTP probe timeout per request.
    """
    def _emit(msg: str) -> None:
        if progress_cb:
            progress_cb(msg)

    hosts = [h for h in hosts if h.get("ip")]
    _emit(f"Scanning {len(hosts)} hosts for home automation devices…")

    # Every port of every host at once: one at a time, each silent host cost
    # len(ports) × port_timeout, which is minutes on a home network.
    ports = sorted({sig.port for sig in _PORT_SIGNATURES})
    probes = [(h["ip"], port) for h in hosts for port in ports]
    is_open = parallel_map(lambda p: _tcp_open(p[0], p[1], port_timeout), probes, workers=64)
    open_ports = {probe for probe, up in zip(probes, is_open) if up}
    if hosts:
        _emit(f"{len(open_ports)} open port(s) found, identifying devices…")

    per_host = parallel_map(lambda h: _match_host(h, open_ports, http_timeout), hosts, workers=16)
    results = [match for matches in per_host for match in matches]
    _emit(f"HA scan complete — {len(results)} signature(s) found")
    return results


def _match_host(host: dict, open_ports: set, http_timeout: float) -> List[HaMatch]:
    """All signatures of one host, at most one per ha_type, the OUI match first."""
    ip, mac = host["ip"], host.get("mac")
    found: Dict[str, HaMatch] = {}

    oui_info = _oui_match(mac)
    if oui_info:
        found[oui_info["ha_type"]] = HaMatch(
            ip=ip, mac=mac, ha_type=oui_info["ha_type"],
            confidence=oui_info["confidence"], label=oui_info["label"],
            detail=f"OUI match: {mac[:8] if mac else '?'}",
        )

    samsung_confirmed = False
    for sig in _PORT_SIGNATURES:
        if sig.ha_type in found or (ip, sig.port) not in open_ports:
            continue
        if sig.ha_type == "synology" and samsung_confirmed:
            continue   # the port is the TV's
        confidence, detail = sig.confidence, f"Port {sig.port} open"
        if sig.probe_path and sig.probe_text:
            body = _http_probe(ip, sig.port, sig.probe_path, http_timeout) or ""
            if sig.probe_text.lower() in body.lower():
                detail += ", banner confirmed"
            elif sig.confirmed_only:
                continue
            else:
                confidence = "low"
                detail += " (banner not confirmed)"
        samsung_confirmed = samsung_confirmed or sig.ha_type == "samsung_tv"
        found[sig.ha_type] = HaMatch(
            ip=ip, mac=mac, ha_type=sig.ha_type, confidence=confidence,
            label=sig.label, detail=detail, answered=True,
        )
    return list(found.values())
