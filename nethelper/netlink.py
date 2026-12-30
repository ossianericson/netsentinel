"""
What the Linux kernel tells every program, without any right: adapters, addresses, the way out and the
neighbours it has talked to.

The same facts as in ``ip`` and ``arp``, but those are separate programs that a small system or a snap
does not have, and /proc/net/arp is closed inside a snap. Only here is asked, nothing is ever changed.
"""
from __future__ import annotations

import errno
import os
import socket
import struct
from typing import Dict, Iterator, List, NamedTuple, Optional, Tuple

_DONE, _ERROR = 3, 2
_GET_LINK, _GET_ADDRESS, _GET_ROUTE, _GET_NEIGHBOUR = 18, 22, 26, 30
_ETHERNET, _UP, _MAIN_TABLE = 1, 1, 254
# In each of these the kernel knows the address behind it. The names are those that `ip` prints.
_STATES = {0x02: "REACHABLE", 0x04: "STALE", 0x08: "DELAY", 0x10: "PROBE", 0x80: "PERMANENT"}
_REACHABLE, _ROUTER = 0x02, 0x80
_FOR_EVER = 0xFFFFFFFF


class Link(NamedTuple):
    name: str
    mac: str
    up: bool
    ethernet: bool      # Ethernet and Wi-Fi, not loopback and not a VPN tunnel


class Address(NamedTuple):
    link: int           # the index of its adapter
    address: str
    prefix: int
    ends_in: int = 0    # seconds. One that came by DHCP has an end, one that somebody typed has none: 0


class Neighbour6(NamedTuple):
    address: str
    mac: str
    state: str
    router: bool


class Route(NamedTuple):
    gateway: str        # "" when the way out has no router, as with some VPNs
    link: int


def _ask(kind: int, header: bytes) -> Iterator[bytes]:
    """Every answer to one question: its body, without the netlink header."""
    # SOCK_DGRAM: a snap lets a program with the plug "network" open that one, and not SOCK_RAW.
    with socket.socket(socket.AF_NETLINK, socket.SOCK_DGRAM, 0) as s:   # type: ignore[attr-defined,unused-ignore]
        s.settimeout(5)
        s.bind((0, 0))
        s.send(struct.pack("=IHHII", 16 + len(header), kind, 0x301, 1, 0) + header)
        while True:
            data = s.recv(1 << 18)
            if not data:
                return
            while len(data) >= 16:
                length, answer = struct.unpack_from("=IH", data)
                if answer == _DONE:
                    return
                if answer == _ERROR:
                    code = -struct.unpack_from("=i", data, 16)[0]
                    if not code:
                        return
                    raise OSError(code, os.strerror(code))
                if length < 16:
                    raise OSError(errno.EPROTO, "the kernel's answer makes no sense")
                yield data[16:length]
                data = data[(length + 3) & ~3:]


def _attributes(data: bytes) -> Dict[int, bytes]:
    found = {}
    while len(data) >= 4:
        length, kind = struct.unpack_from("=HH", data)
        if length < 4:
            break
        found[kind & 0x3FFF] = data[4:length]
        data = data[(length + 3) & ~3:]
    return found


def links() -> Dict[int, Link]:
    """{index: adapter}"""
    found = {}
    for body in _ask(_GET_LINK, struct.pack("=BxHiII", 0, 0, 0, 0, 0)):
        kind, index, flags = struct.unpack_from("=xxHiI", body)
        more = _attributes(body[16:])
        name = more.get(3, b"").rstrip(b"\0").decode("utf-8", "replace")
        found[index] = Link(name, more.get(1, b"").hex(":"), bool(flags & _UP), kind == _ETHERNET)
    return found


def addresses(family: int = socket.AF_INET) -> List[Address]:
    """This PC's IPv4 addresses, or with AF_INET6 those of IPv6."""
    found = []
    for body in _ask(_GET_ADDRESS, struct.pack("=BBBBI", family, 0, 0, 0, 0)):
        prefix, index = struct.unpack_from("=xBxxI", body)
        more = _attributes(body[8:])
        raw = more.get(2) or more.get(1)      # its own address; the other end's on a point-to-point link
        if raw and body[0] == family:         # a kernel without IPv6 answers with everything else it has
            valid = struct.unpack_from("=4xI", more[6])[0] if 6 in more else _FOR_EVER
            found.append(Address(index, socket.inet_ntop(family, raw), prefix, 0 if valid == _FOR_EVER else valid))
    return found


def default_route() -> Optional[Route]:
    """The way to the internet, or None."""
    ways: List[Tuple[int, Route]] = []
    for body in _ask(_GET_ROUTE, struct.pack("=BBBBBBBBI", socket.AF_INET, 0, 0, 0, 0, 0, 0, 0, 0)):
        length, table = struct.unpack_from("=xBxxB", body)
        more = _attributes(body[12:])
        if 15 in more:
            table = struct.unpack("=I", more[15])[0]
        if length or table != _MAIN_TABLE or 4 not in more:
            continue
        metric = struct.unpack("=I", more[6])[0] if 6 in more else 0
        gateway = socket.inet_ntoa(more[5]) if 5 in more else ""
        ways.append((metric, Route(gateway, struct.unpack("=I", more[4])[0])))
    return min(ways, key=lambda way: way[0])[1] if ways else None


def gateways6() -> List[str]:
    """The routers that lead to the internet by IPv6, the best first."""
    ways: List[Tuple[int, str]] = []
    for body in _ask(_GET_ROUTE, struct.pack("=BBBBBBBBI", socket.AF_INET6, 0, 0, 0, 0, 0, 0, 0, 0)):
        more = _attributes(body[12:])
        table = struct.unpack("=I", more[15])[0] if 15 in more else body[4]
        if body[0] == socket.AF_INET6 and not body[1] and table == _MAIN_TABLE and 5 in more:
            metric = struct.unpack("=I", more[6])[0] if 6 in more else 0
            ways.append((metric, socket.inet_ntop(socket.AF_INET6, more[5])))
    return list(dict.fromkeys(gateway for _metric, gateway in sorted(ways)))


def neighbours(answered: bool = False) -> Dict[str, str]:
    """{IPv4 address: MAC} of everything in reach that this PC has talked to. With answered=True only what
    said so within the last seconds: the table also holds devices that have left."""
    found = {}
    for body in _ask(_GET_NEIGHBOUR, struct.pack("=BxxxiHBB", socket.AF_INET, 0, 0, 0, 0)):
        state = struct.unpack_from("=H", body, 8)[0]
        more = _attributes(body[12:])
        if (state == _REACHABLE or not answered and state in _STATES) and len(more.get(2, b"")) == 6 and 1 in more:
            found[socket.inet_ntoa(more[1])] = more[2].hex(":")
    return found


def neighbours6() -> List[Neighbour6]:
    """The same for IPv6."""
    found = []
    for body in _ask(_GET_NEIGHBOUR, struct.pack("=BxxxiHBB", socket.AF_INET6, 0, 0, 0, 0)):
        state, flags = struct.unpack_from("=HB", body, 8)
        more = _attributes(body[12:])
        if body[0] == socket.AF_INET6 and state in _STATES and len(more.get(2, b"")) == 6 and 1 in more:
            found.append(Neighbour6(socket.inet_ntop(socket.AF_INET6, more[1]), more[2].hex(":"), _STATES[state],
                                    bool(flags & _ROUTER)))
    return found
