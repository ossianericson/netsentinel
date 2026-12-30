"""
What a Linux PC knows about its network: its own addresses, its router and the devices it has talked to.

The kernel tells every program, without any right (nethelper/netlink.py). The commands ``ip`` and ``arp`` say the
same, but a snap and many small systems do not have them, and newer distributions do not install ``arp``. They
are asked only where a sandbox forbids the question to the kernel.
"""
from __future__ import annotations

import re
import subprocess
import time
from typing import Dict, List, Optional, Tuple

import psutil

from nethelper import netlink

_IPV4 = r"\d+\.\d+\.\d+\.\d+"

#: Ubuntu and others put a service of their own between a program and the DNS server (systemd-resolved). The first file
#: then names only that one, and the second the servers it asks.
_RESOLV_CONF = ("/etc/resolv.conf", "/run/systemd/resolve/resolv.conf")
_BETWEEN = {"127.0.0.53", "127.0.0.54"}


def addresses() -> List[dict]:
    """This PC's IPv4 addresses in its networks: [{"ip", "mask", "adapter"}], the mask as "24"."""
    try:
        links = netlink.links()
        found = [(links[a.link].name, a.address, str(a.prefix)) for a in netlink.addresses() if a.link in links]
    except OSError:
        said = subprocess.check_output(["ip", "-4", "-o", "addr", "show"], text=True, timeout=5)
        found = re.findall(rf"^\d+:\s+(\S+)\s+inet ({_IPV4})/(\d+)", said, re.MULTILINE)
    return [{"ip": ip, "mask": prefix, "adapter": name} for name, ip, prefix in found
            if not ip.startswith(("127.", "169.254."))]


def lease_ends(main: bool = False) -> Dict[str, int]:
    """{own address: when its lease ends, in seconds since 1970}. The kernel knows it, whoever asked for the lease.
    main: only on the adapter that leads to the internet."""
    try:
        way = netlink.default_route() if main else None
        found = [a for a in netlink.addresses() if a.ends_in and (not main or way and a.link == way.link)]
    except OSError:
        return {}
    now = int(time.time())
    return {a.address: now + a.ends_in for a in found}


def adapters() -> Dict[str, Tuple[str, int, bool]]:
    """{name: (MAC, Mbit/s or 0, connected)}, for a snap: the files that say it are closed there."""
    macs = {link.name: link.mac for link in netlink.links().values()}
    return {name: (macs.get(name, ""), s.speed if s.isup and 0 < s.speed < 1_000_000 else 0, s.isup)
            for name, s in psutil.net_if_stats().items()}


def gateway() -> Optional[str]:
    """The router's address. None without a network, and behind a VPN that has no router."""
    try:
        way = netlink.default_route()
        return way.gateway or None if way else None
    except OSError:
        said = subprocess.check_output(["ip", "route", "show", "default"], text=True, timeout=5)
        m = re.search(rf"default via ({_IPV4})", said)
        return m.group(1) if m else None


def dns_servers() -> List[str]:
    """Who really answers this PC's questions for a name. A snap may not read that where a service stands between."""
    own, behind = (_servers_in(file) for file in _RESOLV_CONF)
    return behind if behind and own and _BETWEEN.issuperset(own) else own


def _servers_in(path: str) -> List[str]:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            rows = [line.split() for line in fh]
    except OSError:
        return []
    return [row[1] for row in rows if len(row) > 1 and row[0] == "nameserver"]


def neighbours() -> Dict[str, str]:
    """{address: MAC} of the devices that this PC has talked to."""
    try:
        return netlink.neighbours()
    except OSError:
        said = _arp_table()
        found = re.findall(rf"({_IPV4})\b.*?[\s(]((?:[\da-fA-F]{{2}}:){{5}}[\da-fA-F]{{2}})\b", said)
        return {ip: mac.lower() for ip, mac in found}


def _arp_table(path: str = "/proc/net/arp") -> str:
    try:
        return subprocess.check_output(["arp", "-n"], text=True, timeout=10)
    except subprocess.CalledProcessError:
        return subprocess.check_output(["arp", "-a"], text=True, timeout=10)
    except FileNotFoundError:
        # An entry of zeros is an address that nobody answered for.
        with open(path, encoding="ascii", errors="replace") as fh:
            return "".join(line for line in fh if "00:00:00:00:00:00" not in line)
