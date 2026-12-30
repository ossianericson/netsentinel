"""modules/ping.py: in a snap the program `ping` does not work, and everything that reads its words has to get them all the same."""
from __future__ import annotations

import socket
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

from modules import ping, plain_probes
from nethelper.adapter import CaptureError

ROUTER = "192.168.1.1"


@pytest.fixture
def snap(monkeypatch):
    """Inside the snap. `asked` is what the helper was asked, `answers` what it says, and None: it may not."""
    here = SimpleNamespace(asked=[], answers=[[1, 12.34, 57]], ways=[])

    def ask(op, args, stop, report):
        here.asked.append((op, args))
        if here.answers is None:
            raise CaptureError("no_permission", "connect_snap")
        report(here.answers[:args["count"]])
        return {"sent": args["count"]}

    def way(address, timeout_s):
        here.ways.append(address)
        return 25.0
    monkeypatch.setattr(ping, "snap", lambda: "/snap/netsentinel/1")
    monkeypatch.setattr(ping.net_helper, "ask", ask)
    monkeypatch.setattr(ping.plain_probes, "round_trip", way)
    monkeypatch.setattr(ping.platform, "system", lambda: "Linux")
    monkeypatch.setattr(subprocess, "run", lambda *a, **_k: pytest.fail(f"started {a[0]}"))
    return here


def test_outside_a_snap_the_program_is_asked(monkeypatch):
    monkeypatch.setattr(ping, "snap", lambda: None)
    started = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: started.append((a, k)) or "done")
    assert ping.run(["-c", "1", ROUTER], timeout=3) == "done"
    assert started == [((["ping", "-c", "1", ROUTER],), {"capture_output": True, "text": True, "timeout": 3})]


def test_every_reader_understands_the_answer_of_the_helper(snap):
    from modules.os_fingerprint import _ping_ttl
    from modules.path_mtu import df_ping
    from modules.service_diagnostics_probes import icmp_probe
    from modules.utils_net import icmp_ping
    assert icmp_ping(ROUTER, timeout=2.0) == 12.34
    assert _ping_ttl(ROUTER) == 57
    assert df_ping(ROUTER, 1472, system="Linux") is True
    snap.answers = [[1, 10.0, 57], [2, 20.0, 57], [4, 30.0, 57]]
    result = icmp_probe(ROUTER, count=4)
    assert (result.min_ms, result.avg_ms, result.max_ms, result.loss_pct) == (10.0, 20.0, 30.0, 25.0) and not result.error
    assert snap.asked == [("ping", {"host": ROUTER, "count": 1, "timeout_s": 2.0, "size": 56, "whole": False}),
                          ("ping", {"host": ROUTER, "count": 1, "timeout_s": 1.0, "size": 56, "whole": False}),
                          ("ping", {"host": ROUTER, "count": 1, "timeout_s": 1.0, "size": 1472, "whole": True}),
                          ("ping", {"host": ROUTER, "count": 4, "timeout_s": 2.0, "size": 56, "whole": False})]
    assert snap.ways == []


def test_nobody_answers(snap):
    from modules.service_diagnostics_probes import icmp_probe
    from modules.utils_net import icmp_ping
    snap.answers = []
    assert icmp_ping(ROUTER) == -1.0 and icmp_probe(ROUTER, count=2).loss_pct == 100.0
    assert ping.run(["-c", "1", ROUTER], timeout=3).returncode == 1 and snap.ways == []


def test_the_search_for_devices_counts_who_answers(snap, monkeypatch):
    from modules import utils

    def ask(_op, args, _stop, report):
        report([[1, 1.0, 64]] if args["host"].endswith((".7", ".9")) else [])
        return {"sent": 1}
    monkeypatch.setattr(ping.net_helper, "ask", ask)
    assert sorted(utils.ping_sweep_subnet("192.168.1.10")) == ["192.168.1.7", "192.168.1.9"]


def test_before_the_snap_is_connected_an_ordinary_connection_tells_the_way(snap):
    """Not a word about the TTL, which only a ping can tell, and no guess about the size of a packet."""
    from modules.os_fingerprint import _ping_ttl
    from modules.path_mtu import df_ping
    from modules.service_diagnostics_probes import icmp_probe
    from modules.utils_net import icmp_ping
    snap.answers = None
    assert icmp_ping(ROUTER) == 25.0 and _ping_ttl(ROUTER) == 0
    result = icmp_probe(ROUTER, count=2)
    assert (result.avg_ms, result.loss_pct) == (25.0, 0.0)
    before = len(snap.ways)
    assert df_ping(ROUTER, 1472, system="Linux") is False and len(snap.ways) == before


def test_an_address_that_counts_on_one_cable_keeps_its_adapter(snap, monkeypatch):
    """Python leaves the adapter out for ff02::1, where all devices of a cable listen: nobody was asked."""
    monkeypatch.setattr(ping.socket, "getaddrinfo", lambda name, *_a, **_k: [
        (socket.AF_INET6, socket.SOCK_DGRAM, 17, "", (name if name.startswith("fe80") else "ff02::1", 0, 0, 3))])
    monkeypatch.setattr(ping.socket, "if_indextoname", lambda number: f"eth{number}", raising=False)
    for host in ("ff02::1%eth3", "fe80::7%eth3"):
        ping.run(["-c", "1", "-W", "1", host], timeout=2, program="ping6")
    assert [args["host"] for _op, args in snap.asked] == ["ff02::1%eth3", "fe80::7%eth3"]


def test_a_name_is_looked_up_and_one_that_nobody_knows_is_an_error(snap, monkeypatch):
    def look_up(name, *_a, **_k):
        if name == "nas.lan":
            return [(socket.AF_INET, socket.SOCK_DGRAM, 17, "", ("192.168.1.9", 0))]
        raise socket.gaierror(-2, "Name or service not known")
    monkeypatch.setattr(ping.socket, "getaddrinfo", look_up)
    done = ping.run(["-c", "1", "nas.lan"], timeout=3)
    assert done.returncode == 0 and "from 192.168.1.9" in done.stdout and snap.asked[0][1]["host"] == "192.168.1.9"
    done = ping.run(["-c", "1", "nowhere.lan"], timeout=3)
    assert done.returncode == 2 and "nowhere.lan" in done.stderr


# ── The way by an ordinary connection ─────────────────────────────────────────

@pytest.fixture
def open_port(monkeypatch):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        monkeypatch.setattr(plain_probes, "_DOORS", (s.getsockname()[1],))
        monkeypatch.setattr(plain_probes, "_last_door", {})
        yield s


needs_linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Windows knocks on a closed port for two seconds")


def test_an_open_port_answers(open_port):
    assert 0 < plain_probes.round_trip("127.0.0.1", 5) < 5000


@needs_linux
def test_a_refusal_is_an_answer_too(monkeypatch):
    monkeypatch.setattr(plain_probes, "_DOORS", (1,))
    monkeypatch.setattr(plain_probes, "_last_door", {})
    assert 0 < plain_probes.round_trip("127.0.0.1", 5) < 5000
    assert plain_probes._last_door == {"127.0.0.1": 1}, "next time only this one is knocked on"


@needs_linux
def test_no_answer_of_any_kind_takes_the_time_that_it_was_given(monkeypatch):
    """A listener whose waiting room is full says nothing at all."""
    with socket.socket() as full:
        full.bind(("127.0.0.1", 0))
        full.listen(0)
        monkeypatch.setattr(plain_probes, "_DOORS", (full.getsockname()[1],))
        monkeypatch.setattr(plain_probes, "_last_door", {})
        held = [socket.socket() for _ in range(4)]
        for s in held:
            s.setblocking(False)
            s.connect_ex(full.getsockname())
        threading.Event().wait(0.1)
        way = plain_probes.round_trip("127.0.0.1", 0.3)
        for s in held:
            s.close()
    assert way == -1.0


def test_an_address_without_a_way_is_no_answer():
    assert plain_probes.round_trip("2001:db8::1", 0.3) == -1.0
