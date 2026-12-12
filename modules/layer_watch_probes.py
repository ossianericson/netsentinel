"""Connection watch — the real network probes behind each round.

Split out of modules/layer_watch.py (Probe Targets audit D3) so the watch stays under
the RULE-AH1 budget before the probe-reachability work. ``layer_watch`` imports every
name here back, and its probe loop looks them up in its own namespace, so tests that
patch ``layer_watch._web_check`` (and the other helpers) still reach the loop.

Never import ``modules.layer_watch`` here: CodeQL counts function-level imports in
cycles too (RULE-LINT5).

Pure Python — no PyQt imports.
"""
from __future__ import annotations

import ipaddress
import logging
import random
import socket
import struct
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, List, Optional, Tuple
from urllib.parse import urlsplit

from modules.probe_settings import DEFAULTS
from modules.utils_net import tcp_probe

log = logging.getLogger(__name__)

__all__ = [
    "DNS_QUERY_NAME", "NCSI_URL", "DNS_TIMEOUT_S", "WEB_TIMEOUT_S", "MODEM_CANDIDATES",
    "find_modem_host",
]

DNS_QUERY_NAME = DEFAULTS.dns_name
NCSI_URL = DEFAULTS.web_url
_NCSI_BODY = b"Microsoft Connect Test"

DNS_TIMEOUT_S          = 2.5
WEB_TIMEOUT_S          = 3.0

# Common management addresses of modems / ISP boxes sitting in front of the
# user's own router (ZTE/Huawei 5G units in bridge mode, DOCSIS cable modems,
# ISP routers in double-NAT setups).
MODEM_CANDIDATES: Tuple[str, ...] = (
    "192.168.254.1", "192.168.100.1", "192.168.8.1",
    "192.168.1.1", "192.168.0.1", "192.168.1.254",
)
_MODEM_PORTS = (80, 443)
_MODEM_PROBE_TIMEOUT_S = 0.8


def _dns_answers(name: str, server: str, timeout: float = DNS_TIMEOUT_S) -> bool:
    """True when ``server`` answers an A query for ``name`` with RCODE 0 and ≥1 answer.

    Header-only check, so a CNAME-first answer still counts — the question is
    whether the resolver works, not what the name resolves to.
    """
    tid = random.randint(0, 0xFFFF)
    query = struct.pack(">HHHHHH", tid, 0x0100, 1, 0, 0, 0)
    for label in name.rstrip(".").split("."):
        query += bytes([len(label)]) + label.encode()
    query += b"\x00" + struct.pack(">HH", 1, 1)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(timeout)
            s.sendto(query, (server, 53))
            data, _ = s.recvfrom(512)
    except OSError:
        return False
    if len(data) < 12:
        return False
    rid, flags, _qd, ancount = struct.unpack(">HHHH", data[:8])
    return rid == tid and (flags & 0x000F) == 0 and ancount > 0


def _web_check(url: str = NCSI_URL) -> bool:
    req = urllib.request.Request(url, headers={"User-Agent": "NetSentinel"})
    try:
        with urllib.request.urlopen(req, timeout=WEB_TIMEOUT_S) as resp:  # noqa: S310 — validated HTTP(S) setting
            if urlsplit(resp.geturl()).hostname != urlsplit(req.full_url).hostname:
                # A captive portal's redirect to its login page is not success; an
                # http -> https upgrade or a path change on the same host is.
                return False
            if url == NCSI_URL:
                return resp.status == 200 and resp.read(64).startswith(_NCSI_BODY)
            return resp.status in (200, 204)
    except Exception:
        # Any failure (timeout, proxy, HTTP error) is the probe's answer: check failed.
        log.debug("layer_watch: connectivity check failed", exc_info=True)
        return False


def _ipv4_or_none(value: str) -> Optional[str]:
    try:
        return str(ipaddress.IPv4Address(value))
    except ValueError:
        return None


def find_modem_host(
    gateway_ip: Optional[str],
    configured: Optional[str] = None,
    tcp_fn: Callable = tcp_probe,
) -> Optional[Tuple[str, int]]:
    """Find a modem / ISP box in front of the router by its management port.

    ``configured`` (the user's modem plugin address) is tried first, then
    well-known addresses — skipping the gateway itself and anything on the
    gateway's own /24, which would be a LAN device, not the modem.
    """
    gw_net = None
    if gateway_ip and _ipv4_or_none(gateway_ip):
        gw_net = ipaddress.IPv4Network(f"{gateway_ip}/24", strict=False)
    candidates: List[str] = []
    if configured and configured != gateway_ip:
        candidates.append(configured)
    for c in MODEM_CANDIDATES:
        if c == gateway_ip or c in candidates:
            continue
        if gw_net is not None and ipaddress.IPv4Address(c) in gw_net:
            continue
        candidates.append(c)
    pairs = [(h, p) for h in candidates for p in _MODEM_PORTS]
    if not pairs:
        return None
    with ThreadPoolExecutor(max_workers=len(pairs), thread_name_prefix="ModemFind") as ex:
        oks = list(ex.map(lambda hp: bool(tcp_fn(hp[0], hp[1], timeout=_MODEM_PROBE_TIMEOUT_S)[0]), pairs))
    for (host, port), ok in zip(pairs, oks):
        if ok:
            return host, port
    return None
