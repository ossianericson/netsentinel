"""
Questions to the network that an ordinary account can ask, with ordinary sockets.

They stand in for the probes of nethelper where that may not send its own packets: for a Linux account
without rights, and on every system for this PC itself, which cannot be reached through its own network
adapter. Same questions, same facts, so a module judges both in the same way. What differs is in the result:

  arp_sweep   the kernel asks, and we read its table of neighbours. "partial": True when the table was full
  tcp_syn     ordinary connections. "how": "connections", because the device sees them and may log them
  udp_probe   ordinary datagrams. The kernel says which of them were refused

round_trip() stands in for a ping (modules/ping.py).
"""
from __future__ import annotations

import errno
import ipaddress
import selectors
import socket
import struct
import sys
import threading
import time
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from nethelper import netlink
from nethelper.adapter import CaptureError
from nethelper.ops import Refused, ports_from
from nethelper.probes import Pace

OPS = ("arp_sweep", "tcp_syn", "udp_probe")

_AT_A_TIME = 256                                 # open sockets; a program may have about a thousand files open
_SYN_ACK, _RST_ACK = 0x12, 0x14
_CONNECTED = (0, errno.EISCONN)
_REFUSED = errno.ECONNREFUSED
_UNDER_WAY = (errno.EINPROGRESS, errno.EWOULDBLOCK, getattr(errno, "WSAEWOULDBLOCK", errno.EWOULDBLOCK))
_WINDOWS_KNOCKS_S = 3.0      # it asks a closed port five times, half a second apart, before it says "refused"
_IP_RECVERR, _MSG_ERRQUEUE, _FROM_ICMP = 11, 0x2000, 2
#: Web, name server, and one that is closed nearly everywhere. No door behind which somebody writes down who knocks.
_DOORS = (443, 80, 53, 7)
_last_door: Dict[str, int] = {}


def ask(op: str, args: Dict[str, Any], stop: threading.Event, report: Callable[..., None]) -> dict:
    return {"arp_sweep": _find_devices, "tcp_syn": _connect, "udp_probe": _send_datagrams}[op](args, stop, report)


def _ask_each(todo: Iterator[Tuple[str, int]], begin: Callable[[str, int], Optional[socket.socket]],
              read: Callable[[socket.socket, str, int], bool], again: Callable[[socket.socket], bool],
              events: int, timeout_s: float, pps: float, stop: threading.Event) -> int:
    """One socket for each (host, port), a few hundred at a time. Returns how many were asked.

    begin() returns None when the answer is known at once, read() True when it has the answer, and again()
    True when a silent one gets as much time once more."""
    pace, asked, more = Pace(pps), 0, True
    waiting: Dict[socket.socket, Tuple[str, int, float]] = {}
    with selectors.DefaultSelector() as ready:
        def drop(s: socket.socket) -> None:
            ready.unregister(s)
            del waiting[s]
            s.close()
        try:
            while (more or waiting) and not stop.is_set():
                room = _AT_A_TIME - len(waiting)
                for _ in range(min(room, pace.due()) if more and room else 0):
                    item = next(todo, None)
                    if item is None:
                        more = False
                        break
                    asked += 1
                    s = begin(*item)
                    if s is not None:
                        waiting[s] = (*item, time.monotonic() + timeout_s)
                        ready.register(s, events)
                wait_s = min(0.1, pace.wait()) if more and room else 0.05
                if not waiting:
                    stop.wait(wait_s)                                         # on Windows select() needs a socket
                for key, _events in ready.select(wait_s) if waiting else []:
                    s = key.fileobj                                           # type: ignore[assignment]
                    if read(s, *waiting[s][:2]):                              # type: ignore[index,arg-type]
                        drop(s)                                               # type: ignore[arg-type]
                now = time.monotonic()
                for s, (host, port, until) in list(waiting.items()):
                    if until <= now:
                        if again(s):
                            waiting[s] = (host, port, now + timeout_s)
                        else:
                            drop(s)
        finally:
            for s in list(waiting):
                drop(s)
    return asked


# ── Connections ───────────────────────────────────────────────────────────────

def _connect(args: Dict[str, Any], stop: threading.Event, report: Callable[..., None]) -> dict:
    if args.get("os_probe"):
        raise CaptureError("no_permission", "an ordinary connection does not show how the device answers")
    hosts, ports = args["hosts"], ports_from(args["ports"])

    def tell(host: str, port: int, code: int) -> bool:
        """Open and closed are facts. Anything else, such as "no route to host", is no answer from there."""
        if code in _CONNECTED:
            report([["answer", host, port, _SYN_ACK, 0, 0, False, []]])
        elif code == _REFUSED:
            report([["answer", host, port, _RST_ACK, 0, 0, False, []]])
        return True

    def begin(host: str, port: int) -> Optional[socket.socket]:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setblocking(False)
        code = s.connect_ex((host, port))
        if code in _UNDER_WAY:
            return s
        tell(host, port, code)
        s.close()
        return None

    timeout_s = max(args.get("timeout_s", 1.0), _WINDOWS_KNOCKS_S if sys.platform == "win32" else 0.0)
    probed = _ask_each(((host, port) for port in ports for host in hosts), begin,
                       lambda s, host, port: tell(host, port, s.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)),
                       lambda _s: False, selectors.EVENT_WRITE, timeout_s, args.get("pps", 500.0), stop)
    return {"probed": probed, "how": "connections"}


# ── Datagrams ─────────────────────────────────────────────────────────────────

def _refusal(s: socket.socket) -> Optional[Tuple[int, int]]:
    """(ICMP type, code) that came back for this socket's datagram, or None. When nobody answers to that address,
    the kernel reports "host unreachable" from this PC itself: that is silence, not a refusal."""
    if not sys.platform.startswith("linux"):
        return 3, 3                              # all that these systems tell: connection refused or reset
    try:
        _data, notes, _flags, _from = s.recvmsg(0, 512, _MSG_ERRQUEUE)
    except OSError:
        return None
    for level, kind, data in notes:
        if (level, kind) == (socket.SOL_IP, _IP_RECVERR) and len(data) >= 8:  # type: ignore[attr-defined,unused-ignore]
            _errno, origin, icmp_type, icmp_code = struct.unpack_from("=IBBB", data)
            sender = socket.inet_ntoa(data[20:24]) if len(data) >= 24 else ""
            if origin == _FROM_ICMP and (icmp_code, sender) != (1, s.getsockname()[0]):
                return icmp_type, icmp_code
    return None


def _send_datagrams(args: Dict[str, Any], stop: threading.Event, report: Callable[..., None]) -> dict:
    host, ports = args["host"], ports_from(args["ports"])
    asked_again: set = set()

    def begin(host: str, port: int) -> Optional[socket.socket]:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setblocking(False)
        if sys.platform.startswith("linux"):
            s.setsockopt(socket.SOL_IP, _IP_RECVERR, 1)                      # type: ignore[attr-defined,unused-ignore]
        try:
            s.connect((host, port))
            s.send(b"")
        except OSError:
            s.close()                            # no way there: silence
            return None
        return s

    def read(s: socket.socket, host: str, port: int) -> bool:
        try:
            s.recv(2048)
            report([["answer", host, port]])
        except BlockingIOError:
            return False
        except OSError:
            refused = _refusal(s)
            if refused is None:
                return False
            report([["refused", host, port, *refused]])
        return True

    def again(s: socket.socket) -> bool:
        if s in asked_again:
            return False
        asked_again.add(s)
        try:
            s.send(b"")
        except OSError:
            return False                         # its last answer is in the queue, or there is no way
        return True

    probed = _ask_each(((host, port) for port in ports), begin, read, again, selectors.EVENT_READ,
                       args.get("timeout_s", 2.0), 1000.0, stop)
    return {"probed": probed}


# ── Who is there ──────────────────────────────────────────────────────────────

def _find_devices(args: Dict[str, Any], stop: threading.Event, _report: Callable[..., None]) -> dict:
    """An empty datagram to every address makes the kernel ask who has it. Its table holds about a thousand
    neighbours, so in a larger network only a part is found."""
    net = ipaddress.IPv4Network(args["net"], strict=False)
    own = netlink.addresses()
    if not any(net.subnet_of(ipaddress.IPv4Network(f"{a.address}/{a.prefix}", strict=False)) for a in own):
        raise Refused("net: this computer is not in it")
    mine, found, refused = {a.address for a in own}, {}, 0
    sockets: List[socket.socket] = []

    def look() -> None:
        found.update({ip: mac for ip, mac in netlink.neighbours(answered=True).items() if ipaddress.IPv4Address(ip) in net})
    try:
        for n, host in enumerate(str(h) for h in net.hosts()):
            if stop.is_set():
                break
            if n % 100 == 0:                     # what waits for an answer counts against the buffer of its socket
                sockets.append(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
                sockets[-1].setblocking(False)
            if host in mine:
                continue
            try:
                sockets[-1].sendto(b"", (host, 9))
            except OSError:
                refused += 1
            if n % 25 == 24:
                look()
        until = time.monotonic() + max(args.get("timeout_s", 2.0), 0.2)
        while time.monotonic() < until and not stop.wait(0.1):
            look()
        look()
    finally:
        for s in sockets:
            s.close()
    return {"devices": [[ip, found[ip]] for ip in sorted(found, key=ipaddress.IPv4Address)], "partial": refused > 0}


# ── How long is the way? ──────────────────────────────────────────────────────

def round_trip(address: str, timeout_s: float) -> float:
    """Milliseconds to the first answer of any kind, or -1.0: ping's question, for a program that may not ping. A port
    that is open answers, and a closed one that says so does too. The next time only that one is asked first."""
    known = _last_door.get(address)
    for doors, seconds in ([((known,), timeout_s / 2), (_DOORS, timeout_s / 2)] if known else [(_DOORS, timeout_s)]):
        port, ms = _knock(address, doors, seconds)
        if port:
            _last_door[address] = port
            return ms
    return -1.0


def _knock(address: str, doors: Tuple[int, ...], timeout_s: float) -> Tuple[int, float]:
    """(the port that answered first, milliseconds), or (0, -1.0)."""
    waiting: Dict[socket.socket, Tuple[int, float]] = {}
    until = time.perf_counter() + timeout_s
    with selectors.DefaultSelector() as ready:
        try:
            for port in doors:
                try:
                    family, _kind, _proto, _name, where = socket.getaddrinfo(address, port, 0, socket.SOCK_STREAM, 0,
                                                                             socket.AI_NUMERICHOST)[0]
                    s = socket.socket(family, socket.SOCK_STREAM)
                except OSError:
                    continue                     # no IPv6 here
                s.setblocking(False)
                waiting[s] = port, time.perf_counter()
                code = s.connect_ex(where)
                if code in (*_CONNECTED, _REFUSED):
                    return port, (time.perf_counter() - waiting[s][1]) * 1000
                if code in _UNDER_WAY:
                    ready.register(s, selectors.EVENT_WRITE)
                else:
                    waiting.pop(s)
                    s.close()
            while waiting and time.perf_counter() < until:
                for key, _events in ready.select(max(0.0, until - time.perf_counter())):
                    s = key.fileobj                                           # type: ignore[assignment]
                    port, begin = waiting[s]
                    if s.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR) in (*_CONNECTED, _REFUSED):
                        return port, (time.perf_counter() - begin) * 1000
                    ready.unregister(s)          # "no route to host" is no answer from there
                    waiting.pop(s)
                    s.close()
        finally:
            for s in waiting:
                s.close()
    return 0, -1.0
