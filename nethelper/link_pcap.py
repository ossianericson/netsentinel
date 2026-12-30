"""
A network adapter through Npcap (Windows) or libpcap (macOS). Both have the same functions.

Called with ctypes, so nothing has to be compiled. Every function has its types declared: without them
ctypes cuts a 64-bit pointer to 32 bits (RULE-WIN11). Linux does not need this file, but has libpcap too,
so the tests run it there against the real thing.
"""
from __future__ import annotations

import ctypes as c
import ctypes.util
import ipaddress
import socket
import struct
import subprocess
import sys
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from nethelper import frames
from nethelper.adapter import COUNTED, FILTERS, FIRST_BYTES, Adapter, CaptureError, my_address

_ETHERNET, _RADIOTAP = 1, 127            # link types
_LOOK_CLOSELY_S = 0.002                  # for probes: how often a new answer is looked for
_BUFFER = 4 << 20
_BATCH = 512
_NO_PERMISSION = (-8, -11)               # PCAP_ERROR_PERM_DENIED, PCAP_ERROR_PROMISC_PERM_DENIED
_ERROR_ROOM = 256


class _Header(c.Structure):
    # A long is 32 bits on Windows and 64 on macOS, as in the C declaration of the time stamp.
    _fields_ = [("sec", c.c_long), ("usec", c.c_long), ("caught", c.c_uint32), ("size", c.c_uint32)]


class _Program(c.Structure):
    _fields_ = [("length", c.c_uint), ("steps", c.c_void_p)]


class _Address(c.Structure):
    pass


_Address._fields_ = [("next", c.POINTER(_Address)), ("address", c.c_void_p), ("mask", c.c_void_p),
                     ("broadcast", c.c_void_p), ("other_end", c.c_void_p)]


class _Device(c.Structure):
    pass


_Device._fields_ = [("next", c.POINTER(_Device)), ("name", c.c_char_p), ("description", c.c_char_p),
                    ("addresses", c.POINTER(_Address)), ("flags", c.c_uint32)]

_TYPES: Dict[str, tuple] = {
    "pcap_findalldevs": (c.c_int, c.POINTER(c.POINTER(_Device)), c.c_char_p),
    "pcap_freealldevs": (None, c.POINTER(_Device)),
    "pcap_create": (c.c_void_p, c.c_char_p, c.c_char_p),
    "pcap_set_snaplen": (c.c_int, c.c_void_p, c.c_int),
    "pcap_set_promisc": (c.c_int, c.c_void_p, c.c_int),
    "pcap_set_timeout": (c.c_int, c.c_void_p, c.c_int),
    "pcap_set_buffer_size": (c.c_int, c.c_void_p, c.c_int),
    "pcap_set_immediate_mode": (c.c_int, c.c_void_p, c.c_int),
    "pcap_set_rfmon": (c.c_int, c.c_void_p, c.c_int),
    "pcap_activate": (c.c_int, c.c_void_p),
    "pcap_setnonblock": (c.c_int, c.c_void_p, c.c_int, c.c_char_p),
    "pcap_geterr": (c.c_char_p, c.c_void_p),
    "pcap_datalink": (c.c_int, c.c_void_p),
    "pcap_compile": (c.c_int, c.c_void_p, c.POINTER(_Program), c.c_char_p, c.c_int, c.c_uint32),
    "pcap_setfilter": (c.c_int, c.c_void_p, c.POINTER(_Program)),
    "pcap_freecode": (None, c.POINTER(_Program)),
    "pcap_next_ex": (c.c_int, c.c_void_p, c.POINTER(c.POINTER(_Header)), c.POINTER(c.c_void_p)),
    "pcap_sendpacket": (c.c_int, c.c_void_p, c.c_char_p, c.c_int),
    "pcap_stats": (c.c_int, c.c_void_p, c.c_void_p),
    "pcap_close": (None, c.c_void_p),
}


_NAME = "pcap"      # not written into find_library(): PyInstaller would pack the build machine's own


def library_paths() -> List[str]:
    if sys.platform == "win32":
        kernel = c.WinDLL("kernel32", use_last_error=True)
        kernel.GetSystemDirectoryW.argtypes = [c.c_wchar_p, c.c_uint]
        kernel.GetSystemDirectoryW.restype = c.c_uint
        room = c.create_unicode_buffer(260)
        kernel.GetSystemDirectoryW(room, 260)
        # The full path, so that no other wpcap.dll can take its place. Npcap has a folder of its own;
        # one level up is where it goes when it is installed in "WinPcap API-compatible Mode".
        return [str(p) for p in (Path(room.value) / "Npcap" / "wpcap.dll", Path(room.value) / "wpcap.dll") if p.exists()]
    found = ctypes.util.find_library(_NAME)
    return [found] if found else []


@lru_cache(maxsize=1)
def _pcap() -> Any:
    """The library. Not remembered when it is missing: Npcap can be installed while the app runs."""
    for path in library_paths():
        try:
            library = c.CDLL(path)
            for name, (result, *arguments) in _TYPES.items():
                function = getattr(library, name)
                function.restype, function.argtypes = result, arguments
            return library
        except (OSError, AttributeError) as exc:
            raise CaptureError("no_driver", f"{path}: {exc}") from exc
    raise CaptureError("no_driver", "Npcap (Windows) or libpcap (macOS) is not installed")


def _ipv4_at(pointer: Optional[int]) -> str:
    """The address in a C sockaddr, "" for another family."""
    if not pointer:
        return ""
    raw = c.string_at(pointer, 8)
    family = raw[1] if sys.platform == "darwin" else struct.unpack("H", raw[:2])[0]
    return socket.inet_ntoa(raw[4:8]) if family == socket.AF_INET else ""


def _devices() -> List[Tuple[str, str, List[Tuple[str, str]]]]:
    """[(name for pcap_create, what it is, [(address, mask)])]"""
    pcap, first, said = _pcap(), c.POINTER(_Device)(), c.create_string_buffer(_ERROR_ROOM)
    if pcap.pcap_findalldevs(c.byref(first), said) != 0:
        raise CaptureError("network", said.value.decode("utf-8", "replace"))
    found = []
    try:
        device = first
        while device:
            addresses, entry = [], device.contents.addresses
            while entry:
                address = _ipv4_at(entry.contents.address)
                if address:
                    addresses.append((address, _ipv4_at(entry.contents.mask)))
                entry = entry.contents.next
            found.append((device.contents.name.decode("utf-8", "replace"),
                          (device.contents.description or b"").decode("utf-8", "replace"), addresses))
            device = device.contents.next
    finally:
        pcap.pcap_freealldevs(first)
    return found


def _named_adapters() -> Dict[str, Tuple[str, str]]:
    """{IPv4 address: (the name that Windows and the user know, MAC)}"""
    import psutil
    known = {}
    for name, entries in psutil.net_if_addrs().items():
        mac = next((e.address for e in entries if e.family == psutil.AF_LINK and e.address), "")
        for entry in entries:
            if entry.family == socket.AF_INET:
                known[entry.address] = (name, mac.replace("-", ":").lower())
    return known


def adapters() -> List[Adapter]:
    """Every adapter that has an IPv4 address and a MAC, by the name that pcap_create() wants."""
    try:
        used = my_address("192.0.2.1")
    except CaptureError:
        used = ""                # offline
    known, found = _named_adapters(), []
    for name, _what, addresses in _devices():
        for address, mask in addresses:
            mac = known.get(address, ("", ""))[1]
            if len(mac) == 17 and mac != "00:00:00:00:00:00" and not address.startswith("127."):
                prefix = bin(struct.unpack("!I", socket.inet_aton(mask or "255.255.255.0"))[0]).count("1")
                found.append(Adapter(name, mac, address, prefix, address == used))
                break
    return found


def user_names() -> Dict[str, str]:
    """{what the user knows an adapter as: pcap's name for it}. "Wi-Fi" or "en0" where it has an address, else
    what the driver calls it, such as "Intel(R) Wi-Fi 6 AX201": an adapter in monitor mode has none."""
    known, found = _named_adapters(), {}
    for pcap_name, what, addresses in _devices():
        names = [known[address][0] for address, _mask in addresses if address in known]
        found[(names or [what or pcap_name])[0]] = pcap_name
    return found


class PcapHandle:
    """One open adapter."""

    def __init__(self, name: str, text: str = "", first_bytes: int = 65535, promiscuous: bool = True,
                 monitor: bool = False, look_s: float = 0.02) -> None:
        self._lib, said = _pcap(), c.create_string_buffer(_ERROR_ROOM)
        self._p: Optional[int] = self._lib.pcap_create(name.encode("utf-8"), said)
        self._dropped, self._first, self._look_s = 0, first_bytes, look_s
        if not self._p:
            raise CaptureError("network", said.value.decode("utf-8", "replace"))
        try:
            self._lib.pcap_set_snaplen(self._p, first_bytes)
            self._lib.pcap_set_promisc(self._p, int(promiscuous))
            self._lib.pcap_set_timeout(self._p, 100)
            self._lib.pcap_set_buffer_size(self._p, _BUFFER)
            self._lib.pcap_set_immediate_mode(self._p, 1)    # each frame can be read as soon as it is there
            if monitor:
                self._lib.pcap_set_rfmon(self._p, 1)
            code = self._lib.pcap_activate(self._p)
            if code < 0:                                     # above 0 is a warning
                raise CaptureError("no_permission" if code in _NO_PERMISSION else "network", self._error(code))
            self.link_type = self._lib.pcap_datalink(self._p)
            if self.link_type != (_RADIOTAP if monitor else _ETHERNET):
                raise CaptureError("network", f"{name} is no {'Wi-Fi adapter in monitor mode' if monitor else 'Ethernet or Wi-Fi adapter'}")
            if text:
                self._filter(text)
            # The library must never wait: on some systems it does so until a frame comes, whatever the
            # time limit, and on a quiet network a stop is then never heard.
            if self._lib.pcap_setnonblock(self._p, 1, said) != 0:
                raise CaptureError("network", said.value.decode("utf-8", "replace"))
        except CaptureError:
            self.close()
            raise

    def _error(self, code: int = -1) -> str:
        said = self._lib.pcap_geterr(self._p) if self._p else b""
        return (said or b"").decode("utf-8", "replace") or f"error {code}"

    def _filter(self, text: str) -> None:
        program = _Program()
        if self._lib.pcap_compile(self._p, c.byref(program), text.encode("ascii"), 1, 0xFFFFFFFF) != 0:
            raise CaptureError("network", self._error())
        try:
            if self._lib.pcap_setfilter(self._p, c.byref(program)) != 0:
                raise CaptureError("network", self._error())
        finally:
            self._lib.pcap_freecode(c.byref(program))

    def read(self, wait_s: float) -> List[Tuple[bytes, int]]:
        found: List[Tuple[bytes, int]] = []
        header, data, until = c.POINTER(_Header)(), c.c_void_p(), time.perf_counter() + wait_s
        while len(found) < _BATCH and self._p:
            code = self._lib.pcap_next_ex(self._p, c.byref(header), c.byref(data))
            if code == 1:
                caught = header.contents.caught
                found.append((c.string_at(data, min(caught, self._first)), header.contents.size))
                continue
            if code != 0:
                raise CaptureError("network", self._error(code))
            left = until - time.perf_counter()                  # nothing there
            if found or left <= 0:
                break
            time.sleep(min(left, self._look_s))
        return found

    def send(self, frame: bytes) -> None:
        if not self._p or self._lib.pcap_sendpacket(self._p, frame, len(frame)) != 0:
            raise CaptureError("network", self._error())

    def lost(self) -> int:
        numbers = (c.c_uint * 16)()                          # received, dropped, dropped by the adapter, …
        if not self._p or self._lib.pcap_stats(self._p, numbers) != 0:
            return 0
        fresh, self._dropped = (numbers[1] - self._dropped) & 0xFFFFFFFF, numbers[1]
        return fresh

    def close(self) -> None:
        if self._p:
            self._lib.pcap_close(self._p)
            self._p = None


class FrameSocket(PcapHandle):
    """The frames of one adapter: all that pass by when promiscuous, else those that are for this PC."""

    def __init__(self, adapter: Adapter, what: str, promiscuous: bool = True) -> None:
        first = FIRST_BYTES if what in COUNTED else 65535
        # Some Wi-Fi drivers do not hand over other people's frames. What goes to this PC and to all is left.
        for everybody in ((True, False) if promiscuous else (False,)):
            try:
                super().__init__(adapter.name, FILTERS[what], first, everybody)
                return
            except CaptureError as exc:
                if exc.code != "network" or not everybody:
                    raise


# ── Probes ────────────────────────────────────────────────────────────────────
# Windows does not let a program send TCP through a raw socket, so whole frames are sent, and that takes
# the MAC of the next stop on the way.

def _next_stop(adapter: Adapter, dst: str) -> str:
    """The router on the way to dst, or dst itself when it is on this network."""
    if ipaddress.IPv4Address(dst) in adapter.network:
        return dst
    if sys.platform == "win32":
        class _Way(c.Structure):         # MIB_IPFORWARDROW: 14 numbers. The fourth is the next stop,
            _fields_ = [("numbers", c.c_uint32 * 14)]
        way, helper = _Way(), c.WinDLL("iphlpapi")
        helper.GetBestRoute.argtypes = [c.c_uint32, c.c_uint32, c.POINTER(_Way)]
        helper.GetBestRoute.restype = c.c_uint32
        if helper.GetBestRoute(struct.unpack("=I", socket.inet_aton(dst))[0], 0, c.byref(way)) != 0:
            raise CaptureError("network", f"no way to {dst}")
        stop = socket.inet_ntoa(struct.pack("=I", way.numbers[3]))
        return dst if way.numbers[5] == 3 or stop == "0.0.0.0" else stop      # and the sixth, 3, says "direct"
    if sys.platform == "darwin":
        said = subprocess.run(["/sbin/route", "-n", "get", dst], capture_output=True, text=True, timeout=5).stdout
        words = [line.split() for line in said.splitlines()]
        return next((w[1] for w in words if len(w) == 2 and w[0] == "gateway:" and w[1][:1].isdigit()), dst)
    from nethelper import netlink
    way_out = netlink.default_route()
    return way_out.gateway if way_out and way_out.gateway else dst


def _macs_of(adapter: Adapter, addresses: Iterable[str]) -> Dict[str, str]:
    """{address: MAC} of everybody on this network who answers. All are asked at once."""
    missing, found = list(dict.fromkeys(addresses)), {}
    link = PcapHandle(adapter.name, FILTERS["arp"], promiscuous=False, look_s=_LOOK_CLOSELY_S)
    try:
        for _ in range(3):
            for n, address in enumerate(missing):
                link.send(frames.arp_request(adapter.mac, adapter.address, address))
                if n % 32 == 31:
                    time.sleep(0.01)
            until = time.perf_counter() + 0.6
            while missing and time.perf_counter() < until:
                for frame, _size in link.read(0.05):
                    said = frames.arp(frame)
                    if said and said[0] == 2 and said[2] in missing:
                        found[said[2]] = said[1]
                        missing.remove(said[2])
            if not missing:
                break
    finally:
        link.close()
    return found


class ProbeSockets:
    """The same as in link_linux.py. The sender is always this PC: a caller cannot forge one."""

    def __init__(self, proto: int, port: int, hosts: Iterable[str]) -> None:
        kind = {frames.TCP: "tcp", frames.UDP: "udp"}[proto]
        hosts = list(hosts)
        own = my_address(hosts[0])
        self._adapter = next((a for a in adapters() if a.address == own), None)
        if self._adapter is None:
            raise CaptureError("network", f"the way to {hosts[0]} is no Ethernet or Wi-Fi adapter")
        self._handle = PcapHandle(self._adapter.name, f"icmp or ({kind} dst port {int(port)})",
                                  promiscuous=False, look_s=_LOOK_CLOSELY_S)
        try:
            stops = {host: _next_stop(self._adapter, host) for host in hosts}
            macs = _macs_of(self._adapter, stops.values())
        except BaseException:
            self._handle.close()
            raise
        self._macs = {host: macs[stop] for host, stop in stops.items() if stop in macs}

    def send(self, dst: str, proto: int, data: bytes) -> None:
        if dst in self._macs:        # else nobody is there: the same as a probe that gets no answer
            adapter = self._adapter
            self._handle.send(frames.ethernet(self._macs[dst], adapter.mac, frames.IPV4,
                                              frames.ipv4(adapter.address, dst, proto, data)))

    def read(self, wait_s: float) -> List[bytes]:
        return [frame[14:] for frame, _size in self._handle.read(wait_s)]

    def close(self) -> None:
        self._handle.close()
