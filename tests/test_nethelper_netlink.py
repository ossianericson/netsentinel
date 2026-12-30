"""nethelper/netlink.py: what the Linux kernel tells every program, compared with what ``ip`` prints."""
from __future__ import annotations

import json
import shutil
import socket
import struct
import subprocess
import sys

import pytest

from nethelper import netlink

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")
needs_ip = pytest.mark.skipif(not shutil.which("ip"), reason="needs the ip command to compare with")


def _ip(*words) -> list:
    return json.loads(subprocess.check_output(["ip", "-j", *words], text=True, timeout=10) or "[]")


@needs_ip
def test_links_are_those_that_ip_lists():
    ours = {link.name: (link.mac, link.up) for link in netlink.links().values()}
    theirs = {x["ifname"].split("@")[0]: (x.get("address", ""), "UP" in x["flags"]) for x in _ip("link")}
    assert ours == theirs
    assert not next(link for link in netlink.links().values() if link.name == "lo").ethernet


@needs_ip
def test_addresses_are_those_that_ip_lists():
    names = {index: link.name for index, link in netlink.links().items()}
    ours = {(names[a.link], a.address, a.prefix) for a in netlink.addresses()}
    theirs = {(x["ifname"].split("@")[0], a["local"], a["prefixlen"]) for x in _ip("-4", "addr") for a in x["addr_info"]}
    assert ours == theirs and ("lo", "127.0.0.1", 8) in ours


def test_an_address_that_came_by_dhcp_has_an_end(monkeypatch):
    def address(last, *seconds):
        return _message(20, struct.pack("=BBBBI", 2, 24, 0, 0, 2) + _attribute(2, socket.inet_aton(f"192.168.1.{last}"))
                        + b"".join(_attribute(6, struct.pack("=IIII", 60, valid, 5, 5)) for valid in seconds))
    monkeypatch.setattr(netlink.socket, "socket", _Kernel([
        address(9, 3600) + address(8, 0xFFFFFFFF) + address(7) + _message(3, bytes(4))]))
    assert [(a.address, a.ends_in) for a in netlink.addresses()] == [
        ("192.168.1.9", 3600), ("192.168.1.8", 0), ("192.168.1.7", 0)]


@needs_ip
def test_the_default_route_is_the_one_that_ip_shows():
    theirs = sorted(_ip("-4", "route", "show", "default"), key=lambda r: r.get("metric", 0))
    ours = netlink.default_route()
    if not theirs:
        assert ours is None
    else:
        assert (ours.gateway, netlink.links()[ours.link].name) == (theirs[0].get("gateway", ""), theirs[0]["dev"])


def _message(kind: int, body: bytes) -> bytes:
    return struct.pack("=IHHII", 16 + len(body), kind, 2, 1, 0) + body


def _attribute(kind: int, value: bytes) -> bytes:
    return (struct.pack("=HH", 4 + len(value), kind) + value).ljust((4 + len(value) + 3) & ~3, b"\0")


class _Kernel:
    """Answers with `parts`, one per recv()."""
    def __init__(self, parts):
        self.parts = list(parts)

    def __call__(self, *_a):
        return self

    __enter__ = __call__

    def __exit__(self, *_a):
        return None

    def bind(self, _a):
        pass

    def settimeout(self, _s):
        pass

    def send(self, data):
        self.asked = data

    def recv(self, _n):
        return self.parts.pop(0)


def test_the_lowest_metric_wins_and_other_tables_do_not_count(monkeypatch):
    def route(gateway, index, metric, table=254, length=0):
        return _message(24, struct.pack("=BBBBBBBBI", 2, length, 0, 0, table, 0, 0, 1, 0)
                        + _attribute(5, socket.inet_aton(gateway)) + _attribute(4, struct.pack("=I", index))
                        + _attribute(6, struct.pack("=I", metric)))
    monkeypatch.setattr(netlink.socket, "socket", _Kernel([
        route("10.0.0.1", 2, 600) + route("192.168.1.1", 3, 100), route("172.16.0.1", 4, 5, table=100)
        + route("10.9.9.9", 5, 1, length=8), _message(3, bytes(4))]))
    assert netlink.default_route() == netlink.Route("192.168.1.1", 3)


def test_neighbours_without_an_answer_are_no_devices(monkeypatch):
    def neighbour(address, mac, state):
        return _message(28, struct.pack("=BxxxiHBB", 2, 3, state, 0, 0) + _attribute(1, socket.inet_aton(address))
                        + (_attribute(2, bytes.fromhex(mac)) if mac else b""))
    monkeypatch.setattr(netlink.socket, "socket", _Kernel([
        neighbour("192.168.1.1", "a0b1c2d3e410", 2) + neighbour("192.168.1.7", "a0b1c2d3e411", 4),
        neighbour("192.168.1.8", "", 1) + neighbour("192.168.1.9", "a0b1c2d3e412", 0x20)
        + neighbour("192.168.1.255", "ffffffffffff", 0x40) + _message(3, bytes(4))]))
    assert netlink.neighbours() == {"192.168.1.1": "a0:b1:c2:d3:e4:10", "192.168.1.7": "a0:b1:c2:d3:e4:11"}


def test_ipv6_neighbours_with_their_state(monkeypatch):
    def neighbour(address, mac, state, flags=0):
        return _message(28, struct.pack("=BxxxiHBB", 10, 3, state, flags, 0)
                        + _attribute(1, socket.inet_pton(socket.AF_INET6, address))
                        + (_attribute(2, bytes.fromhex(mac)) if mac else b""))
    monkeypatch.setattr(netlink.socket, "socket", _Kernel([
        neighbour("fe80::1", "a0b1c2d3e410", 2, 0x80) + neighbour("2001:db8::7", "a0b1c2d3e411", 4),
        neighbour("fe80::8", "", 1) + neighbour("fe80::9", "a0b1c2d3e412", 0x20)
        + neighbour("ff02::fb", "3333000000fb", 0x40) + _message(3, bytes(4))]))
    assert netlink.neighbours6() == [("fe80::1", "a0:b1:c2:d3:e4:10", "REACHABLE", True),
                                     ("2001:db8::7", "a0:b1:c2:d3:e4:11", "STALE", False)]


def test_the_ways_out_by_ipv6(monkeypatch):
    def route(gateway, metric, family=10, table=254, length=0):
        return _message(24, struct.pack("=BBBBBBBBI", family, length, 0, 0, table, 0, 0, 1, 0)
                        + (_attribute(5, socket.inet_pton(socket.AF_INET6, gateway)) if gateway else b"")
                        + _attribute(6, struct.pack("=I", metric)) + _attribute(4, struct.pack("=I", 2)))
    monkeypatch.setattr(netlink.socket, "socket", _Kernel([
        route("fe80::2", 1024) + route("fe80::1", 600), route("fe80::3", 1, table=100) + route("fe80::4", 1, length=64)
        + route("", 256) + route("fe80::1", 700) + route("fe80::9", 1, family=2), _message(3, bytes(4))]))
    assert netlink.gateways6() == ["fe80::1", "fe80::2"]


@needs_ip
def test_the_ways_out_by_ipv6_are_those_that_ip_shows():
    theirs = [r["gateway"] for r in _ip("-6", "route", "show", "default") if "gateway" in r]
    assert sorted(netlink.gateways6()) == sorted(set(theirs))


def test_a_kernel_without_ipv6_answers_with_the_rest_and_that_does_not_count(monkeypatch):
    address = _message(20, struct.pack("=BBBBI", 2, 24, 0, 0, 2) + _attribute(2, socket.inet_aton("192.168.1.9")))
    neighbour = _message(28, struct.pack("=BxxxiHBB", 2, 2, 2, 0, 0) + _attribute(1, socket.inet_aton("192.168.1.1"))
                         + _attribute(2, bytes.fromhex("a0b1c2d3e410")))
    monkeypatch.setattr(netlink.socket, "socket", _Kernel([address + _message(3, bytes(4))]))
    assert netlink.addresses(socket.AF_INET6) == []
    monkeypatch.setattr(netlink.socket, "socket", _Kernel([neighbour + _message(3, bytes(4))]))
    assert netlink.neighbours6() == []


@needs_ip
def test_ipv6_is_what_ip_lists():
    names = {index: link.name for index, link in netlink.links().items()}
    ours = {(names[a.link], a.address, a.prefix) for a in netlink.addresses(socket.AF_INET6)}
    theirs = {(x["ifname"].split("@")[0], a["local"], a["prefixlen"]) for x in _ip("-6", "addr") for a in x["addr_info"]}
    assert ours == theirs
    theirs = {(x["dst"], x["lladdr"]) for x in _ip("-6", "neigh") if "lladdr" in x and x["state"] != ["FAILED"]}
    assert {(n.address, n.mac) for n in netlink.neighbours6()} == theirs


def test_a_refusal_of_the_kernel_is_an_error_not_an_empty_answer(monkeypatch):
    monkeypatch.setattr(netlink.socket, "socket", _Kernel([_message(2, struct.pack("=i", -13) + bytes(16))]))
    with pytest.raises(PermissionError):
        netlink.neighbours()
