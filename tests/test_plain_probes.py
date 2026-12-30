"""modules/plain_probes.py: the questions that an ordinary account can ask with ordinary sockets.

Real sockets on this PC here; in tests/test_nethelper_real.py the same against another computer, by a process
that has given up every right.
"""
from __future__ import annotations

import selectors
import socket
import sys
import threading
import time

import pytest

from modules import plain_probes
from nethelper import ops
from nethelper.adapter import CaptureError

linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")
WINDOWS = sys.platform == "win32"          # there a closed port takes two seconds to say so


def _ask(op, stop=None, **args):
    heard: list = []
    result = plain_probes.ask(op, args, stop or threading.Event(), lambda facts, **_k: heard.extend(facts))
    return result, heard


@pytest.fixture
def listener():
    with socket.create_server(("127.0.0.1", 0)) as s:
        yield s.getsockname()[1]


def _free_port(kind=socket.SOCK_STREAM) -> int:
    with socket.socket(socket.AF_INET, kind) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ── Ordinary connections ──────────────────────────────────────────────────────

def test_open_and_closed_look_as_after_a_syn(listener):
    closed = _free_port()
    result, facts = _ask("tcp_syn", hosts=["127.0.0.1"], ports=f"{closed},{listener}", timeout_s=1)
    assert sorted(f[:4] for f in facts) == sorted([["answer", "127.0.0.1", listener, 0x12], ["answer", "127.0.0.1", closed, 0x14]])
    assert result == {"probed": 2, "how": "connections"}


def test_waiting_for_nobody_is_no_question_to_the_system(listener, monkeypatch):
    """Windows answers a wait for no socket at all with error 10022. Before the first connection, and whenever all
    were answered at once, the whole check of this PC's own ports ended with it (branch check, 2026-12-29)."""
    class AsOnWindows(selectors.SelectSelector):
        def select(self, timeout=None):
            if not self.get_map():
                raise OSError(10022, "An invalid argument was supplied")
            return super().select(timeout)
    monkeypatch.setattr(selectors, "DefaultSelector", AsOnWindows)
    result, facts = _ask("tcp_syn", hosts=["127.0.0.1"], ports=f"{_free_port()},{listener}", timeout_s=1, pps=20.0)
    assert result["probed"] == 2 and len(facts) == 2


def test_a_port_that_says_nothing_is_no_fact():
    """A full backlog: the kernel drops what comes, as a firewall does."""
    with socket.socket() as full:
        full.bind(("127.0.0.1", 0))
        full.listen(0)
        port = full.getsockname()[1]
        held = [socket.socket() for _ in range(4)]
        for s in held:
            s.setblocking(False)
            s.connect_ex(("127.0.0.1", port))
        time.sleep(0.1)
        begin = time.monotonic()
        result, facts = _ask("tcp_syn", hosts=["127.0.0.1"], ports=str(port), timeout_s=0.5)
        for s in held:
            s.close()
    if not facts and sys.platform.startswith("linux"):
        assert 0.4 < time.monotonic() - begin < 1.5
    assert result["probed"] == 1


def test_two_thousand_ports_with_few_open_files(listener, monkeypatch):
    monkeypatch.setattr(plain_probes, "_AT_A_TIME", 50)
    opened = [0, 0]
    real = socket.socket

    class _Counted(real):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            opened[0] += 1
            opened[1] = max(opened)

        def close(self):
            if self.fileno() != -1:
                opened[0] -= 1
            super().close()
    monkeypatch.setattr(plain_probes.socket, "socket", _Counted)
    many = 200 if WINDOWS else 2000
    low = max(1, min(listener - many // 2, 65536 - many))
    _result, facts = _ask("tcp_syn", hosts=["127.0.0.1"], ports=f"{low}-{low + many - 1}", pps=5000, timeout_s=2)
    assert len({f[2] for f in facts}) == many and ["answer", "127.0.0.1", listener, 0x12] in [f[:4] for f in facts]
    assert opened[0] == 0 and opened[1] <= 51


def test_the_pace_holds():
    """Never faster. How much slower is the PC's affair: GitHub's Mac took 6 seconds for this one second of work."""
    begin = time.monotonic()
    _ask("tcp_syn", hosts=["127.0.0.1"], ports="1-100", pps=100, timeout_s=1)
    assert 0.9 < time.monotonic() - begin < 60


@pytest.mark.parametrize("system, wanted, waits", [("win32", 1.0, 3.0), ("win32", 5.0, 5.0), ("linux", 1.0, 1.0), ("darwin", 1.0, 1.0)])
def test_windows_gets_the_time_to_say_that_a_port_is_closed(monkeypatch, system, wanted, waits):
    """It knocks for two seconds before it says so. Given up after one, every closed port counts as filtered."""
    given: list = []
    monkeypatch.setattr(plain_probes.sys, "platform", system)
    monkeypatch.setattr(plain_probes, "_ask_each", lambda *args: given.append(args[5]) or 0)
    _ask("tcp_syn", hosts=["127.0.0.1"], ports="80", timeout_s=wanted)
    assert given == [waits]


def test_a_stop_ends_the_scan_at_once():
    stop = threading.Event()
    threading.Timer(0.3, stop.set).start()
    begin = time.monotonic()
    result, _facts = _ask("tcp_syn", stop=stop, hosts=["127.0.0.1"], ports="1-1000", pps=20, timeout_s=5)
    assert time.monotonic() - begin < 20 and result["probed"] < 500, "all of them take 50 seconds"


def test_the_system_cannot_be_read_from_a_connection():
    with pytest.raises(CaptureError) as e:
        _ask("tcp_syn", hosts=["127.0.0.1"], ports="80", os_probe=True)
    assert e.value.code == "no_permission"


# ── Datagrams ─────────────────────────────────────────────────────────────────

@linux
def test_udp_an_answer_a_refusal_and_silence():
    talks, silent = (socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(2))
    with talks, silent:
        for s in (talks, silent):
            s.bind(("127.0.0.1", 0))
        threading.Thread(target=lambda: talks.sendto(b"hi", talks.recvfrom(99)[1]), daemon=True).start()
        closed = _free_port(socket.SOCK_DGRAM)
        ports = [talks.getsockname()[1], silent.getsockname()[1], closed]
        result, facts = _ask("udp_probe", host="127.0.0.1", ports=",".join(map(str, ports)), timeout_s=0.3)
    assert sorted(facts) == sorted([["answer", "127.0.0.1", ports[0]], ["refused", "127.0.0.1", closed, 3, 3]])
    assert result == {"probed": 3}


# ── Who is there ──────────────────────────────────────────────────────────────

@linux
def test_a_network_that_this_pc_is_not_in_is_refused_as_by_the_helper(monkeypatch):
    monkeypatch.setattr(plain_probes.netlink, "addresses", lambda: [plain_probes.netlink.Address(2, "192.168.1.9", 24)])
    for net in ("10.9.9.0/24", "192.168.0.0/16"):
        with pytest.raises(ops.Refused):
            _ask("arp_sweep", net=net, timeout_s=0.2)


@linux
def test_only_who_answered_now_was_found_by_the_search(monkeypatch):
    """The kernel's table also holds devices that left an hour ago. Those come from the ARP cache."""
    asked, sent = [], []
    monkeypatch.setattr(plain_probes.netlink, "addresses", lambda: [plain_probes.netlink.Address(2, "192.168.1.9", 29)])
    monkeypatch.setattr(plain_probes.netlink, "neighbours", lambda answered=False: asked.append(answered) or {
        "192.168.1.10": "02:00:00:00:00:10", "192.168.7.7": "02:00:00:00:00:77"})

    class _Socket:
        def __init__(self, *_a):
            pass

        def setblocking(self, _on):
            pass

        def sendto(self, data, to):
            sent.append((data, to[0]))

        def close(self):
            pass
    monkeypatch.setattr(plain_probes.socket, "socket", _Socket)
    result, _facts = _ask("arp_sweep", net="192.168.1.8/29", timeout_s=0.3)
    assert result == {"devices": [["192.168.1.10", "02:00:00:00:00:10"]], "partial": False}
    assert set(asked) == {True} and sent == [(b"", f"192.168.1.{n}") for n in (10, 11, 12, 13, 14)]


@linux
def test_a_network_too_large_for_the_kernels_table_is_called_partial(monkeypatch):
    class _Full:
        sent = 0

        def __init__(self, *_a):
            pass

        def setblocking(self, _on):
            pass

        def sendto(self, _data, _to):
            _Full.sent += 1
            if _Full.sent > 1000:
                raise OSError(105, "No buffer space available")

        def close(self):
            pass
    monkeypatch.setattr(plain_probes.netlink, "addresses", lambda: [plain_probes.netlink.Address(2, "10.0.0.9", 20)])
    monkeypatch.setattr(plain_probes.netlink, "neighbours", lambda answered=False: {"10.0.1.1": "02:00:00:00:00:10"})
    monkeypatch.setattr(plain_probes.socket, "socket", _Full)
    result, _facts = _ask("arp_sweep", net="10.0.0.0/20", timeout_s=0.2)
    assert result["partial"] is True and result["devices"]


# ── When they are used ────────────────────────────────────────────────────────

@pytest.fixture
def door(monkeypatch):
    from modules import capture
    went: list = []
    monkeypatch.setattr(capture.plain_probes, "ask", lambda op, *_a: went.append(("plain", op)) or {"devices": []})
    monkeypatch.setattr(capture.ops, "prepare", lambda op, _args: lambda *_a: went.append(("adapter", op)) or {"devices": []})
    monkeypatch.setattr(capture.net_helper, "ask", lambda op, *_a: went.append(("helper", op)) or {"devices": []})

    def go(system, missing, helper, op, **args):
        went.clear()
        monkeypatch.setattr(capture.sys, "platform", system)
        monkeypatch.setattr(capture, "missing", lambda: missing)
        monkeypatch.setattr(capture.net_helper, "in_use", lambda: helper)
        capture.ask(op, **args)
        return went[0][0]
    return go


@pytest.mark.parametrize("system, missing, helper, op, way", [
    ("win32", "", False, "tcp_syn", "adapter"), ("win32", "no_rights", False, "tcp_syn", "adapter"),
    ("win32", "no_driver", False, "arp_sweep", "adapter"), ("darwin", "", False, "udp_probe", "adapter"),
    ("linux", "", False, "tcp_syn", "adapter"), ("linux", "", True, "tcp_syn", "helper"),
    ("linux", "", True, "arp_sweep", "helper"), ("linux", "ask_password", True, "tcp_syn", "plain"),
    ("linux", "no_rights", False, "arp_sweep", "plain"), ("linux", "no_rights", False, "tcp_syn", "plain"),
    ("linux", "", True, "udp_probe", "plain"), ("linux", "", False, "udp_probe", "plain")])
def test_which_way_a_question_goes(door, system, missing, helper, op, way):
    """Windows and Mac always through the driver, as before."""
    assert door(system, missing, helper, op, hosts=["192.168.1.9"]) == way


def test_behind_a_vpn_without_an_adapter_only_a_connection_gets_out(monkeypatch):
    """Npcap sends through Ethernet and Wi-Fi adapters. A port scan then connects; the OS probe cannot."""
    from modules import capture

    def no_way(_stop, _report):
        raise CaptureError("network", "the way to 10.8.0.1 is no Ethernet or Wi-Fi adapter")
    monkeypatch.setattr(capture, "missing", lambda: "")
    monkeypatch.setattr(capture.net_helper, "in_use", lambda: False)
    monkeypatch.setattr(capture.ops, "prepare", lambda *_a: no_way)
    monkeypatch.setattr(capture.plain_probes, "ask", lambda op, *_a: {"how": "connections"})
    assert capture.ask("tcp_syn", hosts=["10.8.0.1"], ports="80") == {"how": "connections"}
    for op, args in (("tcp_syn", {"hosts": ["10.8.0.1"], "os_probe": True}), ("arp_sweep", {"net": "10.8.0.0/24"})):
        with pytest.raises(CaptureError):
            capture.ask(op, **args)


@pytest.mark.parametrize("system", ["win32", "darwin", "linux"])
def test_this_pc_itself_cannot_be_asked_through_an_adapter(door, system):
    assert door(system, "", False, "tcp_syn", hosts=["127.0.0.1"]) == "plain"
