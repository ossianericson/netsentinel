"""
dhcp_lease_scanner.py — DHCP lease inventory reader.

Reads DHCP lease data from the local machine's lease files (Linux/macOS)
or from the Windows ARP cache + ipconfig (Windows fallback) and returns a
structured list of lease records.

This module is safe to import on all platforms; it returns an empty list
when lease files are not present or accessible.

Returned list items are DhcpLease dataclasses:
  mac         — MAC address (lowercase, colon-separated)
  ip          — IPv4 address
  hostname    — hostname offered by DHCP server (empty if not in file)
  expires     — Unix timestamp of lease expiry (0 = never expires, EXPIRES_UNKNOWN = not known)
  server      — DHCP server IP that issued the lease (empty if unknown)
  source      — human label of where the record came from

Not a name_resolver duplicate: this parses DHCP lease *files* for
authoritative lease records (mac/ip/hostname/expiry/server), a different
problem than name_resolver's live best-effort hostname lookup.
"""

from __future__ import annotations

import datetime
import platform
import re
import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List

from modules import linux_net
from modules.utils_net import get_arp_snapshot


# The source does not say when the lease ends. Kept apart from 0 (an infinite lease):
# the page showed every unknown expiry as "Permanent".
EXPIRES_UNKNOWN = -1

_MAC_RE = re.compile(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}$")


@dataclass
class DhcpLease:
    mac:      str = ""
    ip:       str = ""
    hostname: str = ""
    expires:  int = EXPIRES_UNKNOWN   # Unix timestamp; 0 = never expires
    server:   str = ""
    source:   str = ""


# ── dnsmasq lease file parser ─────────────────────────────────────────────────


def _read_dhcp_lease_from_registry() -> tuple:
    """Return (ip, dhcp_server, lease_terminates_epoch) of this PC's own lease.

    Locale-independent by construction: these are typed registry values, not text
    to be parsed. ``LeaseTerminatesTime`` is a REG_DWORD holding a Unix epoch, so
    there is no date format to get wrong. Returns ("", "", 0) on any failure or on a
    non-Windows platform (RULE-WIN1: prefer winreg over subprocess for this data).
    """
    if platform.system() != "Windows":
        return "", "", 0
    try:
        import winreg as _wr
    except ImportError:
        return "", "", 0

    ifaces = r"SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces"
    best: tuple = ("", "", 0)
    live_ips = _local_ip_macs()
    best_live = False
    try:
        with _wr.OpenKey(_wr.HKEY_LOCAL_MACHINE, ifaces) as root:
            for i in range(_wr.QueryInfoKey(root)[0]):
                try:
                    guid = _wr.EnumKey(root, i)
                    with _wr.OpenKey(root, guid) as k:
                        def _v(name):
                            try:
                                return _wr.QueryValueEx(k, name)[0]
                            except OSError:
                                return None
                        # Only adapters holding a real lease are of interest.
                        ip = str(_v("DhcpIPAddress") or "")
                        if not ip or ip == "0.0.0.0":
                            continue
                        expiry = _v("LeaseTerminatesTime") or 0
                        server = _v("DhcpServer") or ""
                        # An adapter that is off keeps its last lease in the registry,
                        # so one whose address is in use now wins; then the longest lease.
                        live = ip in live_ips
                        if (live, int(expiry)) > (best_live, best[2]):
                            best, best_live = (ip, str(server), int(expiry)), live
                except (OSError, ValueError, TypeError):
                    continue  # skip an adapter subkey we cannot read
    except OSError:
        return "", "", 0
    return best


def _local_ip_macs() -> dict:
    """{ipv4: mac} of this PC's own adapters that are up."""
    try:
        import psutil
        stats = psutil.net_if_stats()
        out = {}
        for name, addrs in psutil.net_if_addrs().items():
            if name in stats and not stats[name].isup:
                continue
            mac = next((a.address.replace("-", ":").lower() for a in addrs
                        if a.family == psutil.AF_LINK and a.address), "")
            for a in addrs:
                if a.family == socket.AF_INET:
                    out[a.address] = mac
        return out
    except Exception:
        return {}   # optional detail: the lease is still listed, without its MAC


def _parse_dnsmasq(path: Path) -> List[DhcpLease]:
    """
    dnsmasq format (one lease per line):
      <expiry_ts> <mac> <ip> <hostname> <client-id>
    """
    leases: List[DhcpLease] = []
    try:
        for line in path.read_text(errors="ignore").splitlines():
            parts = line.split()
            if len(parts) < 4:
                continue
            try:
                expires = int(parts[0])
            except ValueError:
                continue   # "duid …" header of the IPv6 section, not a lease
            # Column 2 of an IPv6 lease is an IAID, not a MAC
            mac      = parts[1].lower() if _MAC_RE.match(parts[1].lower()) else ""
            ip       = parts[2]
            hostname = parts[3] if parts[3] != "*" else ""
            leases.append(DhcpLease(
                mac=mac, ip=ip, hostname=hostname,
                expires=expires, source=str(path),
            ))
    except Exception:
        pass  # non-fatal
    return leases


# ── dhclient lease file parser ────────────────────────────────────────────────

def _parse_dhclient(path: Path) -> List[DhcpLease]:
    """
    dhclient format: blocks starting with 'lease {' containing key-value lines.

    dhclient appends a block at every renewal, so the last block for an address is the
    current one. Times are UTC: "expire 1 2026/12/21 10:00:00;" ("epoch N" and "never"
    are the other two forms, dhclient.leases(5)).
    """
    latest: dict = {}
    try:
        content = path.read_text(errors="ignore")
    except Exception:
        return []

    for block in re.split(r"lease\s*\{", content):
        ip_m       = re.search(r"fixed-address\s+([\d.]+)\s*;", block)
        if not ip_m:
            continue
        ip         = ip_m.group(1)
        mac_m      = re.search(r"hardware\s+ethernet\s+([\da-f:]+)\s*;", block, re.I)
        mac        = mac_m.group(1).lower() if mac_m else ""
        host_m     = re.search(r'option\s+host-name\s+"([^"]+)"', block)
        hostname   = host_m.group(1) if host_m else ""
        server_m   = re.search(r"option\s+dhcp-server-identifier\s+([\d.]+)\s*;", block)
        server     = server_m.group(1) if server_m else ""
        latest.pop(ip, None)
        latest[ip] = DhcpLease(
            mac=mac, ip=ip, hostname=hostname,
            expires=_dhclient_expiry(block), server=server, source=str(path),
        )
    return list(latest.values())


def _dhclient_expiry(block: str) -> int:
    m = re.search(r"\bexpire\s+([^;]+);", block)
    value = m.group(1).strip() if m else ""
    if value == "never":
        return 0
    m = re.match(r"epoch\s+(\d+)", value)
    if m:
        return int(m.group(1))
    try:
        dt = datetime.datetime.strptime(value.split(None, 1)[1], "%Y/%m/%d %H:%M:%S")
        return int(dt.replace(tzinfo=datetime.timezone.utc).timestamp())
    except (IndexError, ValueError):
        return EXPIRES_UNKNOWN


# ── Windows fallback — ARP table + ipconfig ───────────────────────────────────

def _windows_arp_leases() -> List[DhcpLease]:
    """
    Windows doesn't expose the router's lease table. This PC's own lease is in the
    registry; the ARP cache adds the other devices this PC has talked to. For those only
    the address is known: when their lease ends, or whether they use DHCP at all, is not
    visible from here, so nothing is claimed. (Every row used to carry this PC's own
    expiry and server, the router included.)
    """
    leases: List[DhcpLease] = []
    # The lease comes from the registry, never from ipconfig text: the "Lease Expires"
    # label and its month names are localized. LeaseTerminatesTime is an epoch.
    ip, server, expires = _read_dhcp_lease_from_registry()
    if ip:
        leases.append(DhcpLease(
            mac=_local_ip_macs().get(ip, ""), ip=ip,
            expires=expires or EXPIRES_UNKNOWN, server=server,
            source="This PC",
        ))
    try:
        for arp_ip, mac in get_arp_snapshot().items():
            leases.append(DhcpLease(mac=mac, ip=arp_ip, source="ARP cache"))
    except Exception:
        pass  # non-fatal
    return leases


# ── Linux / macOS nmcli enrichment ───────────────────────────────────────────

def _nmcli_leases() -> List[DhcpLease]:
    """Try nmcli to get active DHCP leases on Linux with NetworkManager."""
    leases: List[DhcpLease] = []
    try:
        out = subprocess.check_output(
            ["nmcli", "-f", "DHCP4.OPTION", "device", "show"],
            text=True, timeout=8, stderr=subprocess.DEVNULL,
        )
        # One paragraph of key = value options per device
        for paragraph in re.split(r"\n\s*\n", out):
            options = dict(re.findall(r"DHCP4\.OPTION\S*\s+(\w+)\s*=\s*(\S+)", paragraph))
            if options.get("ip_address"):
                expiry = options.get("expiry", "")
                leases.append(DhcpLease(
                    ip=options["ip_address"],
                    server=options.get("dhcp_server_identifier", ""),
                    expires=int(expiry) if expiry.isdigit() else EXPIRES_UNKNOWN,
                    source="nmcli",
                ))
    except Exception:
        pass  # non-fatal
    return leases


# ── Public entry point ────────────────────────────────────────────────────────

_LINUX_LEASE_FILES = [
    Path("/var/lib/misc/dnsmasq.leases"),
    Path("/var/lib/dnsmasq/dnsmasq.leases"),
    Path("/tmp/dhcp.leases"),
    Path("/var/lib/dhcp/dhclient.leases"),
    Path("/var/lib/dhcpcd/dhcpcd.leases"),
    Path("/var/lib/NetworkManager/dhclient-*.conf"),
]


def scan() -> List[DhcpLease]:
    """
    Return a deduplicated list of DhcpLease records from all available sources
    on the current platform.  Never raises; returns an empty list on failure.
    """
    system   = platform.system()
    leases: List[DhcpLease] = []
    seen_ips: set = set()

    if system == "Windows":
        leases.extend(_windows_arp_leases())
    else:
        # dnsmasq
        for p in [
            Path("/var/lib/misc/dnsmasq.leases"),
            Path("/var/lib/dnsmasq/dnsmasq.leases"),
            Path("/tmp/dhcp.leases"),
        ]:
            if p.exists():
                leases.extend(_parse_dnsmasq(p))

        # dhclient
        for p in [
            Path("/var/lib/dhcp/dhclient.leases"),
            Path("/var/lib/dhcpcd/dhcpcd.leases"),
        ]:
            if p.exists():
                leases.extend(_parse_dhclient(p))

        # nmcli enrichment
        leases.extend(_nmcli_leases())
        if system == "Linux":                 # where NetworkManager does not answer, as in a snap
            macs = _local_ip_macs()
            leases.extend(DhcpLease(mac=macs.get(ip, ""), ip=ip, expires=end, source="This PC")
                          for ip, end in linux_net.lease_ends().items())

        # The other addresses in use, as on Windows: only the router knows their leases.
        leases.extend(DhcpLease(mac=mac, ip=ip, source="ARP cache")
                      for ip, mac in get_arp_snapshot().items())   # {} when unreadable, never raises

    # Deduplicate by IP (keep first occurrence)
    deduped: List[DhcpLease] = []
    for lease in leases:
        if lease.ip and lease.ip not in seen_ips:
            seen_ips.add(lease.ip)
            deduped.append(lease)

    return deduped


def verdict(leases: List[DhcpLease]) -> str:
    """Plain-English summary for the page status bar."""
    if not leases:
        return "No DHCP lease data found on this system."
    now = time.time()
    active = sum(1 for l in leases if l.expires == 0 or l.expires > now)
    unknown = sum(1 for l in leases if l.expires == EXPIRES_UNKNOWN)
    text = f"{len(leases)} address(es) found ({active} with an active lease"
    if unknown:
        text += f", {unknown} whose lease is known only to the router"
    return text + ")."
