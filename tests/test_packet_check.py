"""tools/packet_check.py: it says "ok" where the packet code is right, "DIFFERENT" where it is not, and no address."""
from __future__ import annotations

import ctypes.util
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import packet_check as check  # noqa: E402
from nethelper.adapter import Adapter, CaptureError  # noqa: E402
from tests.test_nethelper_real import _in_the_lab  # noqa: E402

HERE = check.Here(Adapter("eth0", "02:00:00:00:00:10", "192.168.77.10", 24, True), "192.168.77.1", "192.168.77.0/24", [80])


@pytest.mark.parametrize("kind", ["linux", "pcap"])
def test_in_a_small_network_all_agree(kind):
    if kind == "pcap" and not ctypes.util.find_library("pcap"):
        pytest.skip("libpcap is not installed")
    found = _in_the_lab(f"check-{kind}")
    assert {k: v for k, v in found["results"].items() if v != check.OK} == {"Ports (UDP)": check.OPEN}, found["said"]
    assert len(found["results"]) == len(check.CHECKS) == 11
    assert not [line for line in found["said"] if re.search(r"\d+\.\d+\.\d+\.\d+|(..:){5}..|packet-check-", line)]


@pytest.mark.parametrize("own, chosen, verdict", [
    ("192.168.77.10", "192.168.77.10", check.OK), ("192.168.77.10", "10.0.0.5", check.DIFFERENT), ("10.8.0.2", "192.168.77.10", check.OPEN)])
def test_the_adapter_that_leads_to_the_internet(monkeypatch, own, chosen, verdict):
    monkeypatch.setattr(check.utils_net, "_primary_ipv4", lambda: own)
    monkeypatch.setattr(check.ops.link, "adapters", lambda: [HERE.me, HERE.me._replace(address="10.0.0.5")])
    assert check.adapters(HERE._replace(me=HERE.me._replace(address=chosen)))[0] == verdict


@pytest.fixture
def answers(monkeypatch):
    """The network as nethelper reports it."""
    def say(facts=(), **result):
        def ask(_op, on_fact=print, **_args):
            for fact in facts:
                on_fact(fact)
            return result
        monkeypatch.setattr(check.capture, "ask", ask)
        monkeypatch.setattr(check.time, "sleep", lambda _s: None)
    return say


def test_a_port_that_is_wrongly_called_open_is_different(answers, monkeypatch):
    monkeypatch.setattr(check, "_connects", lambda _host, port: port == 80)
    answers([["answer", "192.168.77.1", 80, 0x12], ["answer", "192.168.77.1", 81, 0x14]], probed=2)
    assert check.ports(HERE)[0] == check.OK
    answers([["answer", "192.168.77.1", 80, 0x12], ["answer", "192.168.77.1", 443, 0x12]], probed=2)
    verdict, said = check.ports(HERE)
    assert verdict == check.DIFFERENT and "[443]" in said


def test_a_device_with_another_mac_is_different(answers, monkeypatch):
    monkeypatch.setattr(check, "_send", lambda *_a: None)
    monkeypatch.setattr(check, "_by_scapy", lambda _net: {})
    monkeypatch.setattr(check.utils_net, "get_arp_snapshot", lambda: {"192.168.77.1": "02:00:00:00:00:01"})
    answers(devices=[["192.168.77.1", "02:00:00:00:00:01"], ["192.168.77.20", "02:00:00:00:00:02"]])
    assert check.devices(HERE)[0] == check.OK
    answers(devices=[["192.168.77.1", "02:00:00:00:00:ff"]])
    assert check.devices(HERE)[0] == check.DIFFERENT
    answers(devices=[])
    assert check.devices(HERE)[0] == check.DIFFERENT, "not even the router"


def test_many_devices_that_only_scapy_finds_are_different(answers, monkeypatch):
    monkeypatch.setattr(check, "_send", lambda *_a: None)
    monkeypatch.setattr(check.utils_net, "get_arp_snapshot", dict)
    everybody = {f"192.168.77.{n}": f"02:00:00:00:00:{n:02x}" for n in range(20, 40)}
    monkeypatch.setattr(check, "_by_scapy", lambda _net: everybody)
    answers(devices=[[ip, mac] for ip, mac in list(everybody.items())[:18]])
    assert check.devices(HERE)[0] == check.OK, "two phones may have slept"
    answers(devices=[[ip, mac] for ip, mac in list(everybody.items())[:9]])
    assert check.devices(HERE)[0] == check.DIFFERENT


class _Dns:
    """The socket that asks the router an ordinary DNS question."""
    answers = True

    def __init__(self, *_a): pass
    def __enter__(self): return self
    def __exit__(self, *_a): pass
    def settimeout(self, _s): pass
    def sendto(self, *_a): pass

    def recv(self, _n):
        if not self.answers:
            raise TimeoutError
        return b"x"


@pytest.mark.parametrize("dns, said_53, verdict", [
    (True, "answer", check.OK), (True, "refused", check.DIFFERENT), (False, "answer", check.DIFFERENT),
    (False, None, check.OPEN), (True, None, check.OPEN)])
def test_a_router_may_ignore_an_empty_datagram(answers, monkeypatch, dns, said_53, verdict):
    """Many DNS servers do, so silence on port 53 is no proof that the probe got lost."""
    monkeypatch.setattr(_Dns, "answers", dns)
    monkeypatch.setattr(check.socket, "socket", _Dns)
    answers([[said_53, "192.168.77.1", 53]] if said_53 else [])
    assert check.udp_ports(HERE)[0] == verdict


def test_the_kind_of_system_is_not_asked_at_the_dns_port(monkeypatch):
    """Some routers pass port 53 on to a server on the internet, and then that one answers."""
    asked: list = []

    def ask(_op, on_fact, ports, **_args):
        asked.append(ports)
        on_fact(["answer", "192.168.77.1", int(ports), 0x12, 65535, 56 if ports == "53" else 64, True, []])
    monkeypatch.setattr(check.capture, "ask", ask)
    monkeypatch.setattr(check.os_fingerprint, "_ping_ttl", lambda _host: 64)
    assert check.kind_of_system(HERE._replace(open_ports=[53, 80, 443]))[0] == check.OK and asked == ["80"]
    assert check.kind_of_system(HERE._replace(open_ports=[53]))[0] == check.OPEN and asked == ["80"]


def test_what_cannot_be_asked_is_never_ok(monkeypatch):
    def broken(_here):
        raise CaptureError("network", "the adapter is gone")
    monkeypatch.setattr(check, "where_i_am", lambda: HERE)
    monkeypatch.setattr(check, "CHECKS", [("Devices", broken)])
    said: list = []
    assert check.run(said.append) == {"Devices": check.DIFFERENT} and "network" in said[0]


@pytest.mark.parametrize("missing, words", [("no_driver", "npcap.com"), ("no_rights", "administrator")])
def test_without_the_driver_or_the_right_it_says_so(monkeypatch, capsys, missing, words):
    monkeypatch.setattr(check.capture, "missing", lambda: missing)
    assert check.main() == 2 and words in capsys.readouterr().out
