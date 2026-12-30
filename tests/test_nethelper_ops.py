"""nethelper/ops.py: everything a caller says is checked before the first packet leaves."""
from __future__ import annotations

import ipaddress
import threading

import pytest

from nethelper import ops
from nethelper.adapter import Adapter, CaptureError

LAN = Adapter("eth0", "02:00:00:00:00:10", "192.168.1.10", 24, True)
OTHER = Adapter("wlan0", "02:00:00:00:00:11", "10.0.0.5", 16)
BARE = Adapter("eth1", "02:00:00:00:00:12")


class _Link:
    opened: list = []

    def __init__(self, *how, **more):
        type(self).opened.append((*how, more))

    def send(self, *_a):
        pass

    def read(self, _wait):
        return []

    def lost(self):
        return 0

    def close(self):
        type(self).opened.append("closed")


@pytest.fixture
def link(monkeypatch):
    _Link.opened = []
    monkeypatch.setattr(ops.link, "adapters", lambda: [BARE, OTHER, LAN])
    monkeypatch.setattr(ops.link, "FrameSocket", _Link)
    monkeypatch.setattr(ops.link, "ProbeSockets", _Link)
    monkeypatch.setattr(ops.link, "EchoSocket", _Link, raising=False)       # Windows and macOS have none
    return _Link


GOOD = {
    "arp_sweep": {"net": "192.168.1.0/24"},
    "tcp_syn": {"hosts": ["192.168.1.1"], "ports": "22,80,8000-8010"},
    "udp_probe": {"host": "192.168.1.1", "ports": "53,161"},
    "dhcp_discover": {},
    "listen": {"what": "arp"},
    "ping": {"host": "8.8.8.8", "count": 4, "size": 1472, "whole": True},
}


@pytest.mark.parametrize("op, args", GOOD.items())
def test_a_good_question_is_a_job(link, op, args):
    assert callable(ops.prepare(op, args))
    assert link.opened == [], "nothing is opened before it runs"


@pytest.mark.parametrize("op, wrong", [
    ("arp_sweep", {"net": "8.8.8.0/24"}),                 # not attached
    ("arp_sweep", {"net": "192.168.0.0/16"}),             # wider than what is attached
    ("arp_sweep", {"net": "10.0.0.0/16"}),                # attached, but too large for one question
    ("arp_sweep", {"net": "192.168.1.0/24; reboot"}),
    ("arp_sweep", {"net": None}), ("arp_sweep", {"net": ["192.168.1.0/24"]}), ("arp_sweep", {"net": "fe80::/64"}),
    ("arp_sweep", {"timeout_s": 0}), ("arp_sweep", {"timeout_s": 61}), ("arp_sweep", {"timeout_s": "2"}),
    ("arp_sweep", {"timeout_s": float("nan")}), ("arp_sweep", {"timeout_s": True}),
    ("tcp_syn", {"hosts": []}), ("tcp_syn", {"hosts": "192.168.1.1"}), ("tcp_syn", {"hosts": ["192.168.1.1"] * 257}),
    ("tcp_syn", {"hosts": ["router.lan"]}), ("tcp_syn", {"hosts": ["224.0.0.1"]}), ("tcp_syn", {"hosts": ["255.255.255.255"]}),
    ("tcp_syn", {"hosts": ["127.0.0.1"]}), ("tcp_syn", {"hosts": ["0.0.0.0"]}), ("tcp_syn", {"hosts": ["240.0.0.1"]}),
    ("tcp_syn", {"hosts": ["192.168.1.1", 7]}), ("tcp_syn", {"hosts": ["fe80::1"]}),
    ("tcp_syn", {"ports": ""}), ("tcp_syn", {"ports": "0"}), ("tcp_syn", {"ports": "65536"}), ("tcp_syn", {"ports": "9-2"}),
    ("tcp_syn", {"ports": "1;reboot"}), ("tcp_syn", {"ports": [80]}), ("tcp_syn", {"ports": "80," * 3000 + "80"}),
    ("tcp_syn", {"pps": 0}), ("tcp_syn", {"pps": 5001}), ("tcp_syn", {"pps": 1e9}), ("tcp_syn", {"pps": -5}),
    ("tcp_syn", {"os_probe": 1}),
    ("tcp_syn", {"source": "192.168.1.1"}),               # nobody forges a sender
    ("udp_probe", {"host": "192.168.1.255.1"}), ("udp_probe", {"ports": "1-65535"}),
    ("dhcp_discover", {"seconds": 0}), ("dhcp_discover", {"seconds": 3601}), ("dhcp_discover", {"iface": "eth9"}),
    ("listen", {"what": "everything"}), ("listen", {"what": None}), ("listen", {"filter": "port 80"}),
    ("listen", {"iface": "../../etc"}), ("listen", {"iface": 1}), ("listen", {"seconds": 86401}),
    ("ping", {"host": "example.com"}), ("ping", {"host": "224.0.0.1"}), ("ping", {"host": "255.255.255.255"}),
    ("ping", {"host": "127.0.0.1"}), ("ping", {"host": "::1"}), ("ping", {"host": "ff02::1"}), ("ping", {"host": "::"}),
    ("ping", {"host": "fe80::1%../../etc"}), ("ping", {"host": "fe80::1"}), ("ping", {"host": None}),
    ("ping", {"host": "ff02::1%../../etc"}), ("ping", {"host": "ff02::2%lo"}), ("ping", {"host": "ff05::1%lo"}),
    ("ping", {"count": 0}), ("ping", {"count": 101}), ("ping", {"count": 1.5}), ("ping", {"size": -1}), ("ping", {"size": 65500}),
    ("ping", {"whole": 1}), ("ping", {"timeout_s": 61}), ("ping", {"interval": 0}),
    ("shell", {}), ("cancel", {}), (None, {}), (["listen"], {}),
])
def test_a_bad_value_is_refused(link, op, wrong):
    good = GOOD.get(op, {}) if isinstance(op, str) else {}
    with pytest.raises(ops.Refused):
        ops.prepare(op, {**good, **wrong})
    assert link.opened == []


def test_ports_are_read_as_written():
    assert ops.ports_from("22,80,8000-8003,80") == [22, 80, 8000, 8001, 8002, 8003]
    assert len(ops.ports_from("1-65535")) == 65535
    assert ops.ports_from(ops.ports_as_text([443, 22, 23, 24, 80])) == [22, 23, 24, 80, 443]
    assert ops.ports_as_text(range(1, 65536)) == "1-65535"


def test_the_adapter_of_the_network_is_used_not_just_the_default_one(link):
    ops.prepare("arp_sweep", {"net": "10.0.16.0/20", "timeout_s": 0.2})(threading.Event(), lambda *_a, **_k: None)
    assert link.opened[0][0] == OTHER and link.opened[-1] == "closed"


def test_without_a_name_the_way_to_the_internet_is_listened_to(link):
    stop = threading.Event()
    stop.set()
    ops.prepare("listen", {"what": "arp"})(stop, lambda *_a, **_k: None)
    ops.prepare("listen", {"what": "stp", "iface": "eth1"})(stop, lambda *_a, **_k: None)
    assert [entry[:2] for entry in link.opened if entry != "closed"] == [(LAN, "arp"), (BARE, "stp")]


@pytest.mark.parametrize("host", ["192.168.1.1", "1.1.1.1", "2606:4700:4700::1111", "fe80::1%lan0", "ff02::1%lan0"])
def test_a_ping_goes_to_one_address_of_either_kind(link, monkeypatch, host):
    """ff02::1 with an adapter is every device on that one cable: IPv6 finds them that way."""
    monkeypatch.setattr(ops.socket, "if_nametoindex", lambda name: {"lan0": 2}[name])
    assert ops.prepare("ping", {"host": host, "timeout_s": 0.1})(threading.Event(), lambda *_a, **_k: None) == {"sent": 1}
    assert link.opened == [(host, False, {}), "closed"]


def test_windows_and_macos_have_a_program_for_a_ping(link, monkeypatch):
    monkeypatch.delattr(ops.link, "EchoSocket")
    with pytest.raises(ops.Refused):
        ops.prepare("ping", {"host": "192.168.1.1"})


def test_no_adapter_at_all_is_an_error_not_silence(link, monkeypatch):
    monkeypatch.setattr(ops.link, "adapters", lambda: [])
    with pytest.raises(CaptureError) as told:
        ops.prepare("listen", {"what": "arp"})(threading.Event(), lambda *_a, **_k: None)
    assert told.value.code == "network"


def test_the_adapter_is_closed_when_a_job_fails(link, monkeypatch):
    monkeypatch.setattr(_Link, "read", lambda *_a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        ops.prepare("listen", {"what": "arp"})(threading.Event(), lambda *_a, **_k: None)
    assert link.opened[-1] == "closed"


def test_what_the_window_asks_for_is_what_is_allowed():
    """The five questions of the helper. UDP needs no right on Linux, so the helper does not offer it."""
    assert set(ops.HELPER_OPS) == {"arp_sweep", "tcp_syn", "dhcp_discover", "listen", "ping"}
    assert ipaddress.IPv4Network("10.0.0.0/20").num_addresses == 4096 == 1 << (32 - ops.LARGEST_NET)
