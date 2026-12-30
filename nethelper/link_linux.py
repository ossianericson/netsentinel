"""
A Linux network adapter, through the kernel's own sockets. No library is needed.

Opening one takes the right cap_net_raw. The filters are ready-made programs for the kernel, what
``tcpdump -ddd`` prints for adapter.FILTERS (a test compares them), so nothing a caller says ends up in one.
"""
from __future__ import annotations

import ctypes
import errno
import os
import select
import socket
import struct
import time
from typing import Dict, Iterable, List, Tuple

from nethelper import frames, netlink
from nethelper.adapter import COUNTED, FIRST_BYTES, Adapter, CaptureError

_PROGRAMS = {
    "arp": "40 0 0 12;21 0 1 2054;6 0 0 65535;6 0 0 0",
    "stp": "32 0 0 2;21 0 3 3254779904;40 0 0 0;21 0 1 384;6 0 0 65535;6 0 0 0",
    "lldp": "40 0 0 12;21 0 1 35020;6 0 0 65535;6 0 0 0",
    "dns": "40 0 0 12;21 0 6 34525;48 0 0 20;21 0 15 17;40 0 0 54;21 12 0 53;40 0 0 56;21 10 11 53;"
           "21 0 10 2048;48 0 0 23;21 0 8 17;40 0 0 20;69 6 0 8191;177 0 0 14;72 0 0 14;21 2 0 53;"
           "72 0 0 16;21 0 1 53;6 0 0 65535;6 0 0 0",
    "dhcp": "40 0 0 12;21 0 6 34525;48 0 0 20;21 0 15 17;40 0 0 54;21 12 0 68;40 0 0 56;21 10 11 68;"
            "21 0 10 2048;48 0 0 23;21 0 8 17;40 0 0 20;69 6 0 8191;177 0 0 14;72 0 0 14;21 2 0 68;"
            "72 0 0 16;21 0 1 68;6 0 0 65535;6 0 0 0",
    "flows": "40 0 0 12;21 1 0 2048;21 0 1 34525;6 0 0 65535;6 0 0 0",
    "frames": "",
}
# Of an IPv4 packet: only what is addressed to one port. The port is the one number that is filled in.
_TO_PORT = "177 0 0 0;72 0 0 2;21 0 1 {port};6 0 0 65535;6 0 0 0"

_SOL_PACKET, _ADD_MEMBERSHIP, _STATISTICS, _PROMISCUOUS = 263, 1, 6, 1
_ATTACH_FILTER = 26
_EVERY_KIND = 3
_BUFFER = 4 << 20
_BATCH = 512

_ICMPV6, _SOL_RAW, _ICMP_FILTER = 58, 255, 1
_ONLY_ECHO_ANSWERS = struct.pack("I", 0xFFFFFFFE)               # a bit for each kind that is not wanted
_ONLY_ECHO_ANSWERS_V6 = struct.pack("8I", *(0xFFFFFFFD if n == 129 // 32 else 0xFFFFFFFF for n in range(8)))
_TIMESTAMP_NS, _RECV_HOPS, _HOPS = 35, 51, 52
_IP_MTU_DISCOVER, _NEVER_IN_PARTS = 10, 2
#: A packet that does not get far is one without an answer.
_NO_WAY = (errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENOBUFS, errno.EPERM, errno.EMSGSIZE, errno.EADDRNOTAVAIL,
           errno.ECONNREFUSED, errno.EHOSTDOWN, errno.ENETDOWN)


def _filter(s: socket.socket, program: str) -> None:
    steps = b"".join(struct.pack("HBBI", *map(int, step.split())) for step in program.split(";") if step)
    if steps:
        held = ctypes.create_string_buffer(steps)
        s.setsockopt(socket.SOL_SOCKET, _ATTACH_FILTER, struct.pack("HL", len(steps) // 8, ctypes.addressof(held)))


def _refused(exc: OSError) -> CaptureError:
    return CaptureError("no_permission" if exc.errno in (errno.EPERM, errno.EACCES) else "network", str(exc))


def allowed() -> bool:
    """Whether the kernel lets this program listen at all."""
    try:
        socket.socket(socket.AF_PACKET, socket.SOCK_RAW, 0).close()          # type: ignore[attr-defined,unused-ignore]
        return True
    except OSError:
        return False


def adapters() -> List[Adapter]:
    """Every Ethernet and Wi-Fi adapter that is up."""
    way = netlink.default_route()
    where = {a.link: a for a in reversed(netlink.addresses())}      # its first address counts
    found = []
    for index, link in netlink.links().items():
        if link.ethernet and link.up:
            has = where.get(index)
            found.append(Adapter(link.name, link.mac, has.address if has else "", has.prefix if has else 0,
                                 way is not None and way.link == index))
    return found


class FrameSocket:
    """The frames of one adapter: all that pass by when promiscuous, else those that are for this PC."""

    def __init__(self, adapter: Adapter, what: str, promiscuous: bool = True) -> None:
        self._first = FIRST_BYTES if what in COUNTED else 65535
        self._room = bytearray(self._first)
        try:
            # Protocol 0: nothing comes in before the filter is in place.
            self._s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, 0)    # type: ignore[attr-defined,unused-ignore]
        except OSError as exc:
            raise _refused(exc) from exc
        try:
            _filter(self._s, _PROGRAMS[what])
            if promiscuous:
                self._s.setsockopt(_SOL_PACKET, _ADD_MEMBERSHIP, struct.pack(
                    "IHH8s", socket.if_nametoindex(adapter.name), _PROMISCUOUS, 0, b""))
            self._s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, _BUFFER)
            self._s.bind((adapter.name, _EVERY_KIND))
        except OSError as exc:
            self._s.close()
            raise _refused(exc) from exc
        self._ready = select.poll()                                          # type: ignore[attr-defined,unused-ignore]
        self._ready.register(self._s, select.POLLIN)                         # type: ignore[attr-defined,unused-ignore]

    def read(self, wait_s: float) -> List[Tuple[bytes, int]]:
        found: List[Tuple[bytes, int]] = []
        if not self._ready.poll(max(0.0, wait_s) * 1000):
            return found
        room, flags = memoryview(self._room), socket.MSG_DONTWAIT | socket.MSG_TRUNC   # type: ignore[attr-defined,unused-ignore]
        while len(found) < _BATCH:
            try:
                size = self._s.recv_into(room, self._first, flags)      # the whole length, however much fits
            except BlockingIOError:
                break
            except OSError as exc:
                raise CaptureError("network", str(exc)) from exc        # the adapter is gone
            found.append((bytes(room[:min(size, self._first)]), size))
        return found

    def send(self, frame: bytes) -> None:
        try:
            self._s.send(frame)
        except OSError as exc:
            raise CaptureError("network", str(exc)) from exc

    def lost(self) -> int:
        _seen, dropped = struct.unpack("II", self._s.getsockopt(_SOL_PACKET, _STATISTICS, 8))
        return int(dropped)

    def close(self) -> None:
        self._s.close()


class ProbeSockets:
    """The kernel finds the way, fills in the sender and builds the IP header: a caller cannot forge one."""

    def __init__(self, proto: int, port: int, hosts: Iterable[str] = ()) -> None:
        self._sockets: List[socket.socket] = []
        self._ready = select.poll()                                          # type: ignore[attr-defined,unused-ignore]
        try:
            for kind in (proto, frames.ICMP):
                s = socket.socket(socket.AF_INET, socket.SOCK_RAW, kind)
                self._sockets.append(s)
                s.setblocking(False)
                if kind == proto:
                    _filter(s, _TO_PORT.format(port=int(port)))
                s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, _BUFFER)
                self._ready.register(s, select.POLLIN)                       # type: ignore[attr-defined,unused-ignore]
        except OSError as exc:
            self.close()
            raise _refused(exc) from exc

    def send(self, dst: str, proto: int, data: bytes) -> None:
        try:
            self._sockets[0].sendto(data, (dst, 0))
        except (BlockingIOError, InterruptedError):
            pass    # the adapter is busy: the same as a probe that got lost on the way
        except OSError as exc:
            if exc.errno not in (errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENOBUFS, errno.EPERM):
                raise CaptureError("network", str(exc)) from exc
            # no way there, or this PC's own firewall: no answer either

    def read(self, wait_s: float) -> List[bytes]:
        found: List[bytes] = []
        if not self._ready.poll(max(0.0, wait_s) * 1000):
            return found
        for s in self._sockets:
            for _ in range(_BATCH):
                try:
                    found.append(s.recv(2048))
                except BlockingIOError:
                    break
                except OSError as exc:
                    raise CaptureError("network", str(exc)) from exc
        return found

    def close(self) -> None:
        for s in self._sockets:
            s.close()


class EchoSocket:
    """Pings to one address and their answers. The kernel notes when an answer came in, so a busy PC does not make the
    way look longer than it is."""

    def __init__(self, host: str, whole: bool) -> None:
        address, _, adapter = host.partition("%")
        self._by_ipv6 = ":" in address
        self._id = int.from_bytes(os.urandom(2), "big")
        self._left: Dict[int, Tuple[float, int]] = {}            # number -> when it left, by two clocks
        self._ready = select.poll()                                          # type: ignore[attr-defined,unused-ignore]
        try:
            self._s = socket.socket(socket.AF_INET6 if self._by_ipv6 else socket.AF_INET, socket.SOCK_RAW,
                                    _ICMPV6 if self._by_ipv6 else frames.ICMP)
        except OSError as exc:
            raise _refused(exc) from exc
        try:
            self._s.setblocking(False)
            self._s.setsockopt(socket.SOL_SOCKET, _TIMESTAMP_NS, 1)
            if self._by_ipv6:
                self._s.setsockopt(_ICMPV6, _ICMP_FILTER, _ONLY_ECHO_ANSWERS_V6)
                self._s.setsockopt(socket.IPPROTO_IPV6, _RECV_HOPS, 1)
            else:
                self._s.setsockopt(_SOL_RAW, _ICMP_FILTER, _ONLY_ECHO_ANSWERS)
            if whole:
                self._s.setsockopt(socket.IPPROTO_IP, _IP_MTU_DISCOVER, _NEVER_IN_PARTS)
            self._s.connect((address, 0, 0, socket.if_nametoindex(adapter) if adapter else 0) if self._by_ipv6
                            else (address, 0))
        except OSError as exc:
            if exc.errno not in _NO_WAY:
                self._s.close()
                raise _refused(exc) from exc
        self._ready.register(self._s, select.POLLIN)                         # type: ignore[attr-defined,unused-ignore]

    def send(self, number: int, data: bytes) -> None:
        packet = frames.echo(self._by_ipv6, self._id, number, data)
        self._left[number] = time.perf_counter(), time.time_ns()
        try:
            self._s.send(packet)
        except BlockingIOError:
            pass    # the adapter is busy: it got lost on the way
        except OSError as exc:
            if exc.errno not in (*_NO_WAY, errno.EDESTADDRREQ):
                raise CaptureError("network", str(exc)) from exc

    def read(self, wait_s: float) -> List[Tuple[int, float, int]]:
        """(number, milliseconds, TTL) of each answer."""
        found: List[Tuple[int, float, int]] = []
        if not self._ready.poll(max(0.0, wait_s) * 1000):
            return found
        for _ in range(_BATCH):
            try:
                packet, beside, _flags, _sender = self._s.recvmsg(2048, 256)   # type: ignore[attr-defined,unused-ignore]
            except BlockingIOError:
                break
            except OSError as exc:
                if exc.errno not in _NO_WAY:
                    raise CaptureError("network", str(exc)) from exc
                continue                     # a router says that there is no way
            came, hops = 0, -1
            for level, kind, value in beside:
                if (level, kind) == (socket.SOL_SOCKET, _TIMESTAMP_NS):
                    seconds, rest = struct.unpack("ll", value[:struct.calcsize("ll")])
                    came = seconds * 1_000_000_000 + rest
                elif (level, kind) == (socket.IPPROTO_IPV6, _HOPS):
                    hops = struct.unpack("i", value[:4])[0]
            said = frames.echo_answer(packet, hops)
            if said is None or said[0] != self._id or said[1] not in self._left:
                continue
            left, left_by_the_clock = self._left.pop(said[1])
            seen, noted = (time.perf_counter() - left) * 1000, (came - left_by_the_clock) / 1e6
            found.append((said[1], round(noted if 0 < noted < seen else seen, 3), said[2]))     # the clock may be set meanwhile
        return found

    def close(self) -> None:
        self._s.close()
