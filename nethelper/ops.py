"""
The questions that can be asked, and the checks that come first.

prepare() reads every argument and refuses what it does not know. Only the job it returns opens an
adapter and sends. The same checks hold for the helper, where the caller is another program, and inside
the app, so there is one set of them.
"""
from __future__ import annotations

import ipaddress
import re
import socket
import sys
import threading
from typing import Any, Callable, Dict, Iterable, List, Set, Tuple

from nethelper import frames, listeners, probes
from nethelper.adapter import Adapter, choose, my_address

if sys.platform.startswith("linux"):
    from nethelper import link_linux as link
else:
    from nethelper import link_pcap as link      # type: ignore[no-redef]

Job = Callable[[threading.Event, probes.Report], dict]

LARGEST_NET = 20             # prefix: 4,094 addresses in one question
MOST_HOSTS = 256
FASTEST = 5000               # packets a second, as on the page
_MOST_UDP_PORTS = 1024
_MOST_ECHOES, _LARGEST_ECHO = 100, 65000


class Refused(ValueError):
    """The question is not one of ours, or a value makes no sense."""


# ── Checks ────────────────────────────────────────────────────────────────────

def _number(args: Dict[str, Any], name: str, least: float, most: float, default: float) -> float:
    value = args.get(name, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not least <= value <= most:
        raise Refused(f"{name}: a number from {least} to {most}")
    return float(value)


def _whole(args: Dict[str, Any], name: str, least: int, most: int, default: int) -> int:
    if not isinstance(args.get(name, default), int):
        raise Refused(f"{name}: a whole number")
    return int(_number(args, name, least, most, default))


def _host(value: Any) -> str:
    try:
        host = ipaddress.IPv4Address(value) if isinstance(value, str) else None
    except ValueError:
        host = None
    if host is None or host.is_multicast or host.is_unspecified or host.is_reserved or host.is_loopback:
        raise Refused("host: the IPv4 address of a device")
    return str(host)


def _host_of_either_kind(value: Any) -> str:
    """IPv4 as above, or IPv6. An address that counts on one cable only (fe80::) comes with the adapter it is on.
    ff02::1 is every device on that cable, which is how IPv6 finds them."""
    if not isinstance(value, str) or ":" not in value:
        return _host(value)
    try:
        host = ipaddress.IPv6Address(value)
        adapter = host.scope_id or ""
        if adapter:
            socket.if_nametoindex(adapter)
    except (ValueError, OSError):
        raise Refused("host: the address of a device") from None
    everybody = str(host) == f"ff02::1%{adapter}"
    if not everybody and (host.is_multicast or host.is_unspecified or host.is_loopback
                          or host.is_link_local != bool(adapter)):
        raise Refused("host: the address of a device")
    return str(host)


def ports_from(value: Any) -> List[int]:
    """"22,80,8000-8100" as a sorted list, each port once."""
    if not isinstance(value, str) or len(value) > 8192 or not re.fullmatch(r"\d{1,5}(-\d{1,5})?(,\d{1,5}(-\d{1,5})?)*", value):
        raise Refused("ports: such as 22,80,8000-8100")
    found: Set[int] = set()
    for part in value.split(","):
        first, _, last = part.partition("-")
        low, high = int(first), int(last or first)
        if not 1 <= low <= high <= 65535:
            raise Refused("ports: 1 to 65535")
        found.update(range(low, high + 1))
    return sorted(found)


def ports_as_text(ports: Iterable[int]) -> str:
    """The other way round: 1, 2, 3, 80 is "1-3,80"."""
    parts: List[List[int]] = []
    for port in sorted(set(ports)):
        if parts and port == parts[-1][1] + 1:
            parts[-1][1] = port
        else:
            parts.append([port, port])
    return ",".join(str(a) if a == b else f"{a}-{b}" for a, b in parts)


def _adapter(args: Dict[str, Any]) -> Callable[[], Adapter]:
    """Its name is checked now. The best one is looked for when the job runs: it may change."""
    name = args.get("iface", "")
    if not isinstance(name, str) or name and name not in [a.name for a in link.adapters()]:
        raise Refused("iface: the name of a network adapter of this computer")
    return lambda: choose(link.adapters(), name)


def _attached(args: Dict[str, Any]) -> Tuple[ipaddress.IPv4Network, Adapter]:
    value = args.get("net")
    try:
        net = ipaddress.IPv4Network(value, strict=False) if isinstance(value, str) else None
    except ValueError:
        net = None
    if net is None:
        raise Refused("net: an IPv4 network such as 192.168.1.0/24")
    if net.prefixlen < LARGEST_NET:
        raise Refused(f"net: /{LARGEST_NET} or smaller")
    here = [a for a in link.adapters() if a.address and net.subnet_of(a.network) and args.get("iface", a.name) == a.name]
    if not here:
        raise Refused("net: this computer is not in it")
    return net, choose(here)


# ── Questions ─────────────────────────────────────────────────────────────────

def _arp_sweep(args: Dict[str, Any]) -> Job:
    net, me = _attached(args)
    timeout_s = _number(args, "timeout_s", 0.2, 60, 2)

    def job(stop: threading.Event, report: probes.Report) -> dict:
        s = link.FrameSocket(me, "arp", promiscuous=False)
        try:
            return probes.arp_sweep(s, me, net, timeout_s, stop, report)
        finally:
            s.close()
    return job


def _tcp_syn(args: Dict[str, Any]) -> Job:
    hosts = args.get("hosts")
    if not isinstance(hosts, list) or not 1 <= len(hosts) <= MOST_HOSTS:
        raise Refused(f"hosts: a list of 1 to {MOST_HOSTS} addresses")
    hosts = [_host(h) for h in hosts]
    ports, pps = ports_from(args.get("ports")), _number(args, "pps", 0.05, FASTEST, 500)
    timeout_s, os_probe = _number(args, "timeout_s", 0.1, 60, 1), args.get("os_probe", False)
    if not isinstance(os_probe, bool):
        raise Refused("os_probe: true or false")
    return lambda stop, report: probes.tcp_syn(lambda port: link.ProbeSockets(frames.TCP, port, hosts), my_address,
                                               hosts, ports, pps, timeout_s, os_probe, stop, report)


def _udp_probe(args: Dict[str, Any]) -> Job:
    host, ports = _host(args.get("host")), ports_from(args.get("ports"))
    timeout_s = _number(args, "timeout_s", 0.1, 60, 2)
    if len(ports) > _MOST_UDP_PORTS:
        raise Refused(f"ports: at most {_MOST_UDP_PORTS} for UDP")
    return lambda stop, report: probes.udp_probe(lambda port: link.ProbeSockets(frames.UDP, port, [host]), my_address,
                                                 host, ports, timeout_s, stop, report)


def _dhcp_discover(args: Dict[str, Any]) -> Job:
    adapter, seconds = _adapter(args), _number(args, "seconds", 1, 3600, 8)

    def job(stop: threading.Event, report: probes.Report) -> dict:
        me = adapter()
        s = link.FrameSocket(me, "dhcp")
        try:
            return probes.dhcp_discover(s, me, seconds, stop, report)
        finally:
            s.close()
    return job


def _listen(args: Dict[str, Any]) -> Job:
    what = args.get("what")
    if what not in listeners.KINDS:
        raise Refused("what: " + ", ".join(listeners.KINDS))
    adapter, seconds = _adapter(args), _number(args, "seconds", 0.1, 86400, 30)

    def job(stop: threading.Event, report: probes.Report) -> dict:
        s = link.FrameSocket(adapter(), str(what))
        try:
            return listeners.listen(s, str(what), seconds, stop, report)
        finally:
            s.close()
    return job


def _ping(args: Dict[str, Any]) -> Job:
    """Linux only. Windows and macOS have a program for it that everybody may use."""
    host, count = _host_of_either_kind(args.get("host")), _whole(args, "count", 1, _MOST_ECHOES, 1)
    size, timeout_s = _whole(args, "size", 0, _LARGEST_ECHO, 56), _number(args, "timeout_s", 0.1, 60, 2)
    whole = args.get("whole", False)
    if not isinstance(whole, bool) or whole and ":" in host:
        raise Refused("whole: true or false, and by IPv4 only")
    open_echo = getattr(link, "EchoSocket", None)
    if open_echo is None:
        raise Refused("ping: on Linux only")

    def job(stop: threading.Event, report: probes.Report) -> dict:
        s = open_echo(host, whole)
        try:
            return probes.ping(s, count, bytes(size), timeout_s, stop, report)
        finally:
            s.close()
    return job


_OPS: Dict[str, Tuple[Callable[[Dict[str, Any]], Job], frozenset]] = {
    "arp_sweep": (_arp_sweep, frozenset({"net", "iface", "timeout_s"})),
    "tcp_syn": (_tcp_syn, frozenset({"hosts", "ports", "pps", "timeout_s", "os_probe"})),
    "udp_probe": (_udp_probe, frozenset({"host", "ports", "timeout_s"})),
    "dhcp_discover": (_dhcp_discover, frozenset({"iface", "seconds"})),
    "listen": (_listen, frozenset({"what", "iface", "seconds"})),
    "ping": (_ping, frozenset({"host", "count", "timeout_s", "size", "whole"})),
}
#: What the helper on Linux offers. A UDP scan needs no right there.
HELPER_OPS = ("arp_sweep", "dhcp_discover", "listen", "ping", "tcp_syn")


def prepare(op: Any, args: Dict[str, Any]) -> Job:
    """Check a question. The job does it: job(stop, report) returns what is left to say at the end."""
    if not isinstance(op, str) or op not in _OPS:
        raise Refused("op: not known")
    read, known = _OPS[op]
    extra = sorted(str(name) for name in set(args) - known)
    if extra:
        raise Refused(f"not known: {', '.join(extra)}"[:120])
    return read(args)
