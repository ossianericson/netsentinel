"""nethelper with real packets, on both ways to an adapter: the kernel's sockets (Linux) and libpcap, which
has the same functions as Npcap on Windows. The network is made of kernel namespaces (_packet_lab.py)."""
from __future__ import annotations

import ctypes
import ctypes.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

_CHILD = Path(__file__).resolve().parent / "_packet_lab.py"
FAR, NEAR = "02:00:00:00:00:01", "02:00:00:00:00:10"
ROUTER, PRINTER = "192.168.77.1", "192.168.77.20"


def _own_network() -> list:
    """The command that starts a program as root of an empty network of its own, or [] where that is not allowed."""
    if not sys.platform.startswith("linux") or not shutil.which("unshare") or not shutil.which("ip"):
        return []
    for words in (["unshare", "-Urn"], ["unshare", "-n"]):
        if subprocess.run([*words, "ip", "link", "add", "x0", "type", "veth", "peer", "name", "x1"],
                          capture_output=True, check=False).returncode == 0:
            return words
    return []


def _in_the_lab(kind: str) -> dict:
    network = _own_network()
    if not network:
        pytest.skip("no network namespaces here")
    r = subprocess.run([*network, sys.executable, str(_CHILD), kind], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.fixture(scope="module", params=["linux", "pcap"])
def found(request):
    if request.param == "pcap" and not ctypes.util.find_library("pcap"):
        pytest.skip("libpcap is not installed")
    return _in_the_lab(request.param)


def test_the_adapter_is_known_by_name_address_and_network(found):
    assert found["adapters"] == {"ve0": [NEAR, "192.168.77.10", 24, True]}


def test_a_sweep_finds_who_is_there(found):
    assert found["sweep"]["done"] == {"devices": [[ROUTER, FAR], [PRINTER, FAR]]}


def test_open_closed_and_nobody_there(found):
    assert found["tcp"]["done"] == {"probed": 4}
    assert sorted(f[:4] for f in found["tcp"]["facts"]) == [["answer", ROUTER, 80, 0x12], ["answer", ROUTER, 81, 0x14]]


def test_the_answer_of_a_linux_system(found):
    [fact] = found["system"]["facts"]
    assert fact[4:] == [65160, 64, True, ["MSS", "SAckOK", "Timestamp", "NOP", "WScale"]]


def test_ten_thousand_ports_at_five_thousand_a_second(found):
    facts = found["fast"]["facts"]
    assert len({f[2] for f in facts}) == len(facts) == 10_000 and {f[3] for f in facts} == {0x14}
    assert found["fast"]["seconds"] >= 1.9, "never faster than asked"


def test_a_udp_answer_and_a_refusal(found):
    assert sorted(found["udp"]["facts"]) == [["answer", PRINTER, 161], ["refused", PRINTER, 162, 3, 3]]


def test_nobody_there_is_silence(found):
    """After three seconds without an answer to "who has this address" the Linux kernel sends itself an ICMP
    "host unreachable". That is no firewall in between."""
    assert found["nobody"]["facts"] == []


def test_ping(found):
    pings = found["ping"]
    if not pings:
        pytest.skip("Windows and macOS have a program for it that everybody may use")
    facts = {name: [(f[0], f[2]) for f in said["facts"]] for name, said in pings.items()}
    by_ipv6 = {"no way": [], "by IPv6": [(1, 64)]} if "by IPv6" in facts else {}
    assert facts == {"three": [(1, 64), (2, 64), (3, 64)], "nobody": [], "fits": [(1, 64)], "too large": [],
                     "in parts": [(1, 64)], **by_ipv6}
    assert all(0 < f[1] < 50 for f in pings["three"]["facts"]) and 1.9 < pings["three"]["seconds"] < 4
    assert pings["three"]["done"] == {"sent": 3}


def test_a_dhcp_server_answers(found):
    facts = found["dhcp"]["facts"]
    assert facts and all(f == [FAR, ROUTER, 2, "192.168.77.99", {
        "53": "02", "54": "c0a84d01", "3": "c0a84d01", "51": "00000e10"}] for f in facts)


def test_what_passes_by(found):
    assert [1, NEAR, "192.168.77.10", ROUTER, NEAR] in found["arp"]["facts"]
    assert [2, FAR, ROUTER, "192.168.77.10", FAR] in found["arp"]["facts"]
    assert found["stp"]["facts"][0] == [FAR, "424203" + "00" * 43]
    assert found["lldp"]["facts"][0][0] == FAR and "4e657453656e74696e656c" in found["lldp"]["facts"][0][1]
    assert found["dns"]["facts"] == [["192.168.77.10", NEAR, ROUTER, False, "example.com"]]
    opened = {(f[2], f[3], f[6]): f[9] for f in found["flows"]["facts"] if f[4] == "tcp" and f[6] in (80, 81)}
    assert opened == {("192.168.77.10", ROUTER, 80): 1, ("192.168.77.10", ROUTER, 81): 1}
    assert [NEAR, "ff:ff:ff:ff:ff:ff", 20, 20 * 142] in found["frames"]["facts"]


def test_a_rush_is_counted_or_admitted(found):
    """Forty thousand frames a second. What cannot be read is told, never left out in silence."""
    rush = found["rush"]
    counted = [f for f in rush["facts"] if f[:2] == [NEAR, FAR] and f[3] == f[2] * 1014]
    assert sum(f[2] for f in counted) + rush["missed"] >= 40_000
    assert sum(f[2] for f in counted) >= 20_000


def test_an_adapter_that_is_gone_is_an_error(found):
    assert found["bad adapter"] == "network"


def test_an_account_without_any_right_finds_the_same():
    """Devices, open and closed ports, UDP answers and refusals: only listening needs the right."""
    found = _in_the_lab("plain")
    assert found["rights"] == "none"
    assert found["sweep"]["done"] == {"devices": [[ROUTER, FAR], [PRINTER, FAR]], "partial": False}
    assert sorted(f[:4] for f in found["tcp"]["facts"]) == [["answer", ROUTER, 80, 0x12], ["answer", ROUTER, 81, 0x14]]
    assert found["tcp"]["done"] == {"probed": 4, "how": "connections"}
    assert len({f[2] for f in found["fast"]["facts"]}) == 3000 and found["fast"]["seconds"] < 4
    assert sorted(found["udp"]["facts"]) == [["answer", PRINTER, 161], ["refused", PRINTER, 162, 3, 3],
                                             ["refused", PRINTER, 163, 3, 3]]
    assert found["nobody"]["facts"] == [], "nobody there is silence, not a refusal"
    assert found["gateway"][0] == ROUTER and found["neighbours"][ROUTER] == FAR


def test_the_ready_made_filters_are_what_libpcap_makes_of_the_words():
    """link_linux.py holds programs for the kernel, link_pcap.py the words. Both have to mean the same."""
    if not sys.platform.startswith("linux") or not ctypes.util.find_library("pcap"):
        pytest.skip("needs libpcap on Linux")
    from nethelper import link_linux, link_pcap
    from nethelper.adapter import FILTERS

    class Step(ctypes.Structure):
        _fields_ = [("code", ctypes.c_ushort), ("jt", ctypes.c_ubyte), ("jf", ctypes.c_ubyte), ("k", ctypes.c_uint32)]
    pcap = link_pcap._pcap()
    pcap.pcap_open_dead.restype, pcap.pcap_open_dead.argtypes = ctypes.c_void_p, [ctypes.c_int, ctypes.c_int]
    dead = pcap.pcap_open_dead(1, 65535)
    for what, words in FILTERS.items():
        if not words:
            assert link_linux._PROGRAMS[what] == ""
            continue
        program = link_pcap._Program()
        assert pcap.pcap_compile(dead, ctypes.byref(program), words.encode(), 1, 0) == 0
        steps = ctypes.cast(program.steps, ctypes.POINTER(Step))[:program.length]
        assert ";".join(f"{s.code} {s.jt} {s.jf} {s.k}" for s in steps) == link_linux._PROGRAMS[what], what
    pcap.pcap_close(dead)
