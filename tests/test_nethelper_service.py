"""nethelper/service.py and rights.py: who may ask the helper, and what it is still able to do."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the helper is for Linux")

from nethelper import service  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
as_root = pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() != 0, reason="needs root")


# ── Who may ask ───────────────────────────────────────────────────────────────

def _groups(monkeypatch, **known):
    def by_name(name):
        if name not in known:
            raise KeyError(name)
        return type("Group", (), {"gr_gid": known[name]})
    monkeypatch.setattr(service.grp, "getgrnam", by_name)


@pytest.mark.parametrize("uid, groups, allowed", [
    (0, {0}, True), (1000, {1000, 27}, True), (1000, {1000, 990}, True), (1000, {1000}, False), (1000, {1000, 4, 24}, False)])
def test_root_and_administrators_may(monkeypatch, uid, groups, allowed):
    _groups(monkeypatch, sudo=27, netsentinel=990)
    monkeypatch.delenv("SNAP_INSTANCE_NAME", raising=False)
    assert service.may_ask(service.Caller(1, uid, groups, "")) is allowed


@pytest.mark.parametrize("label, allowed", [
    ("snap.netsentinel.netsentinel (enforce)", True), ("unconfined", False), ("snap.other.app (enforce)", False),
    ("snap.netsentinel-evil.app (enforce)", False), ("", True)])      # "": no AppArmor on this system
def test_in_a_snap_only_its_own_window_may(monkeypatch, label, allowed):
    _groups(monkeypatch, sudo=27)
    monkeypatch.setenv("SNAP_INSTANCE_NAME", "netsentinel")
    assert service.may_ask(service.Caller(1, 1000, {27}, label)) is allowed
    assert not service.may_ask(service.Caller(1, 1000, {1000}, "snap.netsentinel.netsentinel (enforce)")), "nor anybody in it"


def test_the_kernel_says_who_is_calling():
    a, b = socket.socketpair(socket.AF_UNIX)
    with a, b:
        caller = service.caller_of(a)
    assert (caller.pid, caller.uid) == (os.getpid(), os.geteuid())
    assert {os.getegid(), *os.getgroups()} <= caller.groups


class _Service:
    def __init__(self, path, **how):
        self.listener = socket.socket(socket.AF_UNIX)
        self.listener.bind(str(path))
        self.listener.listen()
        self.path, self.said = str(path), []
        self.thread = threading.Thread(target=service.serve, args=(self.listener, self.said.append), kwargs=how, daemon=True)
        self.thread.start()

    def call(self):
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(5)
        s.connect(self.path)
        return s, s.makefile(encoding="utf-8")


def test_a_stranger_is_told_so_and_heard_no_further(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "may_ask", lambda _caller: False)
    there = _Service(tmp_path / "s", idle_s=30)
    s, lines = there.call()
    assert json.loads(lines.readline()) == {"ev": "error", "id": None, "code": "not_allowed", "detail": ""}
    assert lines.readline() == ""
    assert "refused" in there.said[-1] and str(os.geteuid()) in there.said[-1]


@pytest.mark.parametrize("may", [True, False])
def test_the_same_caller_is_written_down_once(tmp_path, monkeypatch, may):
    """A window that may not ask tries again every few seconds. That filled the system's log."""
    monkeypatch.setattr(service, "may_ask", lambda _caller: may)
    there = _Service(tmp_path / "s", idle_s=30)
    for _ in range(3):
        s, lines = there.call()
        lines.readline()
        lines.close()
        s.close()
        time.sleep(0.1)
    assert len(there.said) == 1 and str(os.getpid()) in there.said[0]


def test_four_conversations_for_one_account_and_the_fifth_waits_for_none(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "may_ask", lambda _caller: True)
    there = _Service(tmp_path / "s", idle_s=30)
    open_ = [there.call() for _ in range(service.MOST_CALLS)]
    assert all("protocol" in json.loads(lines.readline()) for _s, lines in open_)
    _s, lines = there.call()
    assert json.loads(lines.readline())["code"] == "busy"
    open_[0][0].shutdown(socket.SHUT_RDWR)
    until, code = time.monotonic() + 5, "busy"
    while code == "busy" and time.monotonic() < until:
        code = json.loads(there.call()[1].readline()).get("code", "fine")
    assert code == "fine"


def test_it_ends_when_nobody_asks(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "may_ask", lambda _caller: True)
    there = _Service(tmp_path / "s", idle_s=0.3)
    s, lines = there.call()
    lines.readline()
    time.sleep(0.8)
    assert there.thread.is_alive(), "not while somebody is there"
    lines.close()
    s.close()
    there.thread.join(5)
    assert not there.thread.is_alive()


# ── What it is still able to do ───────────────────────────────────────────────

def _state(pid) -> dict:
    lines = Path(f"/proc/{pid}/status").read_text().splitlines()
    return {k: v.split() for k, v in (line.split(":", 1) for line in lines if ":" in line)}


@as_root
def test_the_helper_keeps_one_right_and_no_way_back():
    p = subprocess.Popen([sys.executable, "-m", "nethelper", "--stdio"], cwd=ROOT, text=True,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        hello = json.loads(p.stdout.readline())
        state = _state(p.pid)
        assert hello["protocol"] == 1
        assert state["Uid"] == ["65534"] * 4 and state["Gid"] == ["65534"] * 4 and state["Groups"] == []
        net_raw = f"{1 << 13:016x}"
        assert (state["CapPrm"], state["CapEff"], state["CapBnd"]) == ([net_raw],) * 3
        assert state["CapInh"] == state["CapAmb"] == ["0" * 16] and state["NoNewPrivs"] == ["1"]
        p.stdin.write('{"id":1,"op":"listen","args":{"what":"arp","iface":"lo"}}\n')
        p.stdin.flush()
        assert json.loads(p.stdout.readline())["code"] == "bad_request", "loopback is no network"
        p.stdin.close()
        assert p.wait(5) == 0
    finally:
        p.kill()


@as_root
def test_started_by_an_ordinary_account_it_says_that_it_has_no_right():
    r = subprocess.run([sys.executable, "-m", "nethelper", "--stdio"], cwd=ROOT, text=True, input="",
                       capture_output=True, timeout=20, preexec_fn=lambda: (os.setgroups([]), os.setgid(65534), os.setuid(65534)))
    assert r.returncode == 1 and json.loads(r.stdout)["code"] == "no_permission"


def test_in_a_snap_it_becomes_the_account_that_snapd_made_for_services(monkeypatch, tmp_path):
    """The filter of a snap lets a service change to that one only. As "nobody" it ended at once, and snapd started it
    again and again."""
    became = []
    monkeypatch.setattr(service.rights, "keep_only_net_raw", lambda uid, gid: became.append((uid, gid)))
    monkeypatch.setattr(service.pwd, "getpwnam", lambda name: service.pwd.struct_passwd(
        ({"_daemon_": "_daemon_"}[name], "x", 584792, 584792, "", "/nonexistent", "/usr/bin/false")))
    monkeypatch.delenv("LISTEN_FDS", raising=False)
    monkeypatch.setenv("SNAP_INSTANCE_NAME", "netsentinel")
    service.main(["--socket"])
    monkeypatch.delenv("SNAP_INSTANCE_NAME")
    service.main(["--socket"])
    assert became == [(584792, 584792), (65534, 65534)]


def test_a_service_that_cannot_give_up_its_rights_says_so_and_ends_in_peace(tmp_path):
    """An error at the end makes systemd start it again, for the same call that still waits, until it blocks the socket."""
    code = ("import os, sys; sys.path.insert(0, sys.argv[1]); os.dup2(int(sys.argv[2]), 3); os.environ['LISTEN_FDS'] = '1'\n"
            "from nethelper import rights, service\n"
            "def refused(*account): raise PermissionError(1, 'not in this sandbox')\n"
            "rights.keep_only_net_raw = refused\n"
            "sys.exit(service.main(['--socket']))")
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(tmp_path / "s"))
    listener.listen()
    with listener, socket.socket(socket.AF_UNIX) as caller:
        caller.settimeout(20)
        caller.connect(str(tmp_path / "s"))
        done = subprocess.run([sys.executable, "-c", code, str(ROOT), str(listener.fileno())], pass_fds=[listener.fileno()],
                              capture_output=True, text=True, timeout=60)
        answer = caller.makefile(encoding="utf-8").read()
    assert done.returncode == 0, done.stderr
    assert json.loads(answer) == {"ev": "error", "id": None, "code": "no_permission", "detail": ""}


def test_without_a_way_to_talk_it_explains_itself():
    r = subprocess.run([sys.executable, "-m", "nethelper"], cwd=ROOT, text=True, capture_output=True, timeout=20)
    assert r.returncode == 2 and "NetSentinel starts it" in r.stderr
