"""modules/net_helper.py: the window's side of the Linux helper. The other side is the real Session, with
jobs that do as they are told; the way to it is a real socket, or a stand-in for pkexec."""
from __future__ import annotations

import json
import os
import socket
import stat
import sys
import threading
import time

import pytest

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the helper is for Linux")

from modules import net_helper as nh  # noqa: E402
from nethelper import ops, session  # noqa: E402
from nethelper.adapter import CaptureError  # noqa: E402


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    """An ordinary account, the switch on, no helper anywhere, no password window."""
    monkeypatch.setattr(nh, "_ordinary_account", lambda: True)
    monkeypatch.setattr(nh, "_SYSTEM_SOCKET", str(tmp_path / "net.sock"))
    for name in ("SNAP", "SNAP_COMMON", "NETSENTINEL_NET_HELPER"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    (tmp_path / "bin").mkdir()
    nh.set_enabled(True)
    yield
    nh.close()
    nh.set_enabled(False)


def _in_the_snap(monkeypatch, common):
    monkeypatch.setenv("SNAP", "/snap/netsentinel/1")
    monkeypatch.setenv("SNAP_COMMON", str(common))
    monkeypatch.setattr(nh.sys, "frozen", True, raising=False)
    monkeypatch.setattr(nh.sys, "executable", "/snap/netsentinel/1/usr/lib/netsentinel/NetSentinel")


@pytest.fixture
def jobs(monkeypatch):
    """What the helper does with a question: args["do"] says it."""
    waiting: list = []

    def count(stop, report):
        report([[1], [2]])
        report([[3]], missed=4)
        return {"frames": 3}

    def wait(stop, report):
        waiting.append(stop)
        assert stop.wait(20)
        return {"frames": 0}

    def fail(_stop, _report):
        raise CaptureError("network", "eth0 is down")

    def flood(stop, report):
        for n in range(3000):
            report([[n]])
        return {"frames": 3000}
    kinds = {"count": count, "wait": wait, "fail": fail, "flood": flood}
    monkeypatch.setattr(session.ops, "prepare", lambda _op, args: kinds[args["do"]])
    monkeypatch.setattr(session.ops.link, "adapters", lambda: [])
    monkeypatch.setattr(session.ops.link, "allowed", lambda: True)
    monkeypatch.setattr(session, "_last_dhcp", [0.0])
    return waiting


class _Service:
    """A socket that is always answered, by `talk(connection)`."""

    def __init__(self, path, talk=None):
        self.path, self.calls, self.open = path, 0, []
        self._talk = talk or (lambda c: session.Session(c.fileno(), c.fileno()).run())
        self.listener = socket.socket(socket.AF_UNIX)
        self.listener.bind(str(path))
        self.listener.listen()
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                connection, _ = self.listener.accept()
            except OSError:
                return
            self.calls += 1
            self.open.append(connection)
            threading.Thread(target=self._one, args=(connection,), daemon=True).start()

    def _one(self, connection):
        with connection:
            self._talk(connection)

    def kill(self):
        for connection in self.open:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # over already
        self.open.clear()


def _says(line: dict):
    return lambda c: (c.sendall(json.dumps(line).encode() + b"\n"), time.sleep(0.2))


@pytest.fixture
def service(tmp_path, jobs):
    s = _Service(tmp_path / "net.sock")
    yield s
    s.kill()
    s.listener.close()


# ── When it is asked at all ───────────────────────────────────────────────────

def test_it_is_off_unless_somebody_switches_it_on(monkeypatch):
    nh.set_enabled(False)
    assert not nh.in_use()
    monkeypatch.setenv("NETSENTINEL_NET_HELPER", "1")
    assert nh.in_use()
    monkeypatch.setenv("NETSENTINEL_NET_HELPER", "0")
    assert not nh.in_use()


def test_root_and_other_systems_never_need_it(monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    nh.set_enabled(True)
    assert not nh.in_use()
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    assert nh.in_use()
    for system in ("win32", "darwin"):
        monkeypatch.setattr(nh.sys, "platform", system)
        assert not nh.in_use()


# ── What stands in the way ────────────────────────────────────────────────────

def test_a_helper_that_answers_is_ready(service):
    assert nh.state() == nh.READY
    assert nh.state() == nh.READY and service.calls == 1, "one conversation is enough"


@pytest.mark.parametrize("line, snap, expected", [
    ({"ev": "error", "id": None, "code": "not_allowed", "detail": ""}, False, nh.JOIN_GROUP),
    ({"helper": "NetSentinel", "protocol": 2, "ops": [], "interfaces": [], "listens": True}, False, nh.OUTDATED),
    ({"helper": "NetSentinel", "protocol": 1, "ops": [], "interfaces": [], "listens": False}, False, nh.MISSING),
    ({"helper": "NetSentinel", "protocol": 1, "ops": [], "interfaces": [], "listens": False}, True, nh.CONNECT_SNAP),
    ({"ev": "error", "id": None, "code": "busy", "detail": ""}, False, nh.MISSING),
])
def test_what_the_helper_says_first_decides(tmp_path, monkeypatch, line, snap, expected):
    if snap:
        _in_the_snap(monkeypatch, tmp_path)
    s = _Service(tmp_path / "net.sock", _says(line))
    assert nh.state() == expected
    s.listener.close()


def test_no_helper_and_a_password_window(tmp_path):
    _pkexec(tmp_path, "exit 0")
    assert nh.state() == nh.ASK_PASSWORD


def test_no_helper_and_no_password_window():
    assert nh.state() == nh.MISSING


def test_a_snap_never_asks_for_a_password(tmp_path, monkeypatch):
    _pkexec(tmp_path, "exit 0")
    _snapctl(tmp_path, "exit 1")
    _in_the_snap(monkeypatch, tmp_path)
    assert nh.state() == nh.CONNECT_SNAP


def _snapctl(tmp_path, body: str) -> None:
    program = tmp_path / "bin" / "snapctl"
    program.write_text(f"#!/bin/sh\n{body}\n")
    program.chmod(0o755)


@pytest.mark.parametrize("answer, expected", [
    ("exit 0", nh.READY), ("exit 1", nh.CONNECT_SNAP),
    ("echo 'error: cannot communicate with server' >&2; exit 1", nh.READY)])
def test_in_a_snap_snapd_knows_whether_the_command_was_typed(tmp_path, monkeypatch, service, answer, expected):
    """The helper was asked for it every few seconds. Each time the system wrote down that something was refused."""
    _in_the_snap(monkeypatch, tmp_path)
    _snapctl(tmp_path, f'[ "$*" = "is-connected network-control" ] || exit 7\n{answer}')
    assert nh.state() == expected
    assert service.calls == (expected == nh.READY)


def test_in_a_snap_after_the_command_a_helper_that_is_silent_is_told_as_that(tmp_path, monkeypatch):
    """Nobody is sent to type the same command again."""
    _in_the_snap(monkeypatch, tmp_path)
    _snapctl(tmp_path, "exit 0")
    assert nh.state() == nh.MISSING


def test_started_in_the_terminal_of_another_snap_it_is_no_snap(tmp_path, monkeypatch):
    """An editor that is a snap hands its variables to what is started in it. NetSentinel then told a user of the .deb to
    connect a snap that is not there."""
    _pkexec(tmp_path, "exit 0")
    monkeypatch.setenv("SNAP", "/snap/code/201")
    monkeypatch.setenv("SNAP_COMMON", "/var/snap/code/common")
    assert nh.state() == nh.ASK_PASSWORD


def test_a_socket_that_nobody_answers_does_not_hold_the_window_up(tmp_path, monkeypatch):
    monkeypatch.setattr(nh, "_START_S", 0.5)
    told: list = []
    nh.on_change(told.append)
    s = _Service(tmp_path / "net.sock", lambda _c: time.sleep(30))
    begin = time.monotonic()
    assert nh.state() == nh.STARTING, "it may only be slow"
    assert time.monotonic() - begin < 3
    until = time.monotonic() + 5
    while told != [nh.STARTING, nh.MISSING] and time.monotonic() < until:
        time.sleep(0.05)
    assert told == [nh.STARTING, nh.MISSING] and nh.state() == nh.MISSING, "it had its time"
    s.listener.close()


def test_a_slow_helper_is_waited_for_by_a_check_and_not_by_the_window(tmp_path, jobs, monkeypatch):
    """Just after login on a slow PC, systemd needs seconds to start it. The app gave it 1.5 and then said that it does
    not answer and that the PC has to be restarted (virtual machine, 2026-12-29)."""
    monkeypatch.setattr(nh, "_HELLO_S", 0.2)
    slow = threading.Event()

    def talk(c):
        slow.wait(10)
        session.Session(c.fileno(), c.fileno()).run()
    s = _Service(tmp_path / "net.sock", talk)
    told: list = []
    nh.on_change(told.append)
    begin = time.monotonic()
    assert [nh.state() for _ in range(3)] == [nh.STARTING] * 3
    assert time.monotonic() - begin < 1.5 and s.calls <= 2, "one more call is enough"
    answers: list = []
    check = threading.Thread(target=lambda: answers.append(_ask("count")[0]))
    check.start()
    time.sleep(0.5)
    assert not answers, "a check waits"
    slow.set()
    check.join(5)
    assert answers == [{"frames": 3}] and nh.state() == nh.READY
    assert told == [nh.STARTING, nh.READY], "every page hears of it"
    s.listener.close()


def test_closing_the_app_while_the_helper_starts(tmp_path, monkeypatch):
    monkeypatch.setattr(nh, "_HELLO_S", 0.1)
    slow = threading.Event()

    def talk(c):
        slow.wait(10)
        try:
            c.sendall(b'{"helper": "NetSentinel", "protocol": 1, "ops": [], "interfaces": [], "listens": true}\n')
            time.sleep(0.5)
        except OSError:
            pass  # the first call, which the app has given up
    s = _Service(tmp_path / "net.sock", talk)
    assert nh.state() == nh.STARTING
    nh.close()
    slow.set()
    time.sleep(0.5)
    assert nh._talk is None, "nobody talks to it any more"
    s.listener.close()


# ── Questions ─────────────────────────────────────────────────────────────────

def _ask(do, stop=None, op="listen"):
    heard, missed = [], []

    def report(facts, missed_now=0, **kw):
        heard.extend(facts)
        missed.append(kw.get("missed", missed_now))
    result = nh.ask(op, {"do": do}, stop or threading.Event(), report)
    return result, heard, sum(missed)


def test_facts_come_in_order_and_the_result_at_the_end(service):
    assert _ask("count") == ({"frames": 3}, [[1], [2], [3]], 4)


def test_an_error_of_the_helper_is_an_error_here(service):
    with pytest.raises(CaptureError) as e:
        _ask("fail")
    assert (e.value.code, str(e.value)) == ("network", "eth0 is down")


def test_a_stop_ends_the_question_on_the_other_side_too(service, jobs):
    stop = threading.Event()
    threading.Timer(0.3, stop.set).start()
    begin = time.monotonic()
    assert _ask("wait", stop)[0] == {"frames": 0}
    assert time.monotonic() - begin < 1.5 and jobs[0].is_set()


def test_the_helper_dies_and_nobody_calls_that_a_result(service, jobs):
    failed: list = []

    def listen():
        try:
            _ask("wait")
        except CaptureError as exc:
            failed.append(exc.code)
    threads = [threading.Thread(target=listen) for _ in range(3)]
    for t in threads:
        t.start()
    while len(jobs) < 3:
        time.sleep(0.01)
    service.kill()
    for t in threads:
        t.join(3)
    assert failed == ["gone"] * 3
    assert _ask("count")[0] == {"frames": 3} and service.calls == 2, "the next question starts it again"


def test_forty_questions_at_a_time(service):
    results: list = []
    threads = [threading.Thread(target=lambda: results.append(_ask("count", op="tcp_syn"))) for _ in range(40)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert results == [({"frames": 3}, [[1], [2], [3]], 4)] * 40 and service.calls == 1


def test_the_dhcp_question_waits_for_its_turn(service, monkeypatch):
    monkeypatch.setattr(session, "_DHCP_EVERY_S", 0.6)
    begin = time.monotonic()
    for _ in range(2):
        assert _ask("count", op="dhcp_discover")[0] == {"frames": 3}
    assert 0.5 < time.monotonic() - begin < 3


def test_a_page_that_cannot_keep_up_is_told_what_it_missed(service, monkeypatch):
    monkeypatch.setattr(nh, "_MOST_WAITING", 100)
    heard, missed = [], []

    def report(facts, missed_now=0, **kw):
        if not heard:
            time.sleep(1)
        heard.extend(facts)
        missed.append(kw.get("missed", missed_now))
    nh.ask("listen", {"do": "flood"}, threading.Event(), report)
    assert len(heard) + sum(missed) == 3000 and len(heard) >= 100


def test_without_a_helper_a_question_fails_and_no_window_opens(tmp_path):
    _pkexec(tmp_path, f"touch {tmp_path}/opened")
    with pytest.raises(CaptureError) as e:
        _ask("count")
    assert e.value.code == "no_permission"
    assert not (tmp_path / "opened").exists(), "a password is asked for after a click, never by itself (RULE-UX8)"


# ── The password ──────────────────────────────────────────────────────────────

def _pkexec(tmp_path, body: str) -> None:
    """A stand-in for the desktop's pkexec."""
    script = tmp_path / "bin" / "pkexec"
    script.write_text(f"#!/bin/sh\nPATH=/usr/bin:/bin\n{body}\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)


_HELPER = """import sys, json
print(json.dumps({"helper": "NetSentinel", "protocol": 1, "ops": [], "interfaces": [], "listens": True}), flush=True)
for line in sys.stdin:
    m = json.loads(line)
    print(json.dumps({"id": m["id"], "ev": "done", "result": {"argv": sys.argv[1:]}}), flush=True)
"""


def test_after_the_password_the_helper_talks_over_its_own_pipes(tmp_path):
    (tmp_path / "helper.py").write_text(_HELPER, encoding="utf-8")
    _pkexec(tmp_path, f'sleep 0.3; exec {sys.executable} {tmp_path}/helper.py "$@"')
    told: list = []
    nh.on_change(told.append)
    assert nh.state() == nh.ASK_PASSWORD
    assert nh.connect() == nh.READY == nh.state()
    argv = _ask("count")[0]["argv"]
    assert argv[-1] == "--stdio" and argv[-2].endswith(("nethelper/__main__.py", "--net-helper"))
    child = nh._talk.other
    nh.close()
    assert child.wait(3) == 0, "it ends with the window"
    assert told == [nh.ASK_PASSWORD, nh.READY]


@pytest.mark.parametrize("body", ["exit 126", "exit 127", "echo 'not json'", "exec sleep 0.2"])
def test_a_password_window_that_was_closed(tmp_path, body):
    _pkexec(tmp_path, body)
    assert nh.connect() == nh.ASK_PASSWORD == nh.state()


def test_the_window_stays_awake_while_the_password_is_typed(tmp_path):
    _pkexec(tmp_path, "exec sleep 30")
    answer: list = []
    waiting = threading.Thread(target=lambda: answer.append(nh.connect()))
    waiting.start()
    time.sleep(0.3)
    begin = time.monotonic()
    assert nh.state() == nh.ASK_PASSWORD and time.monotonic() - begin < 0.5
    nh.close()                               # NetSentinel is closed while the window is still there
    waiting.join(3)
    assert not waiting.is_alive() and answer == [nh.ASK_PASSWORD]


def test_the_command_starts_the_helper_and_nothing_else(monkeypatch):
    command = nh._command()
    assert command[0] == sys.executable and command[-1] == "--stdio" and "-I" in command and "-B" in command
    assert os.path.isfile(command[-2])
    monkeypatch.setattr(nh.sys, "frozen", True, raising=False)
    monkeypatch.setattr(nh.sys, "executable", "/tmp/.mount_NetSen12/usr/lib/netsentinel/NetSentinel")
    beside = ["/tmp/.mount_NetSen12/usr/lib/netsentinel/netsentinel-net", "--stdio"]
    assert nh._command() == beside, "root never starts the window"
    monkeypatch.setenv("APPIMAGE", "/home/me/NetSentinel.AppImage")
    monkeypatch.setenv("APPDIR", "/tmp/.mount_Terminal")
    assert nh._command() == beside, "the variables of the AppImage that it was started from"
    monkeypatch.setenv("APPDIR", "/tmp/.mount_NetSen12")
    assert nh._command() == ["/home/me/NetSentinel.AppImage", "--net-helper", "--stdio"]


@pytest.mark.parametrize("channel, stored, on", [
    ("installed", None, True), ("appimage", None, True), ("source", None, False),
    ("installed", False, False), ("source", True, True)])
def test_the_packages_bring_the_helper_and_the_switch_can_turn_it_off(monkeypatch, channel, stored, on):
    import app
    from types import SimpleNamespace
    monkeypatch.setattr("modules.utils.install_channel", lambda: channel)
    switched: list = []
    monkeypatch.setattr(nh, "set_enabled", switched.append)
    asked: list = []
    app._switch_net_helper(SimpleNamespace(
        value=lambda key, default, type: asked.append(key) or (default if stored is None else stored)))
    assert switched == [on] and asked == ["experimental/net_helper"]


@pytest.mark.parametrize("breaks, code, said", [
    ("", 0, "smoke-listen OK (through the helper)"),
    ("eth0 is down", 1, "smoke-listen FAILED: eth0 is down (through the helper)")])
def test_the_start_check_of_the_packages_really_listens(monkeypatch, capsys, service, breaks, code, said):
    """NetSentinel --smoke-listen, which the try-out of the packages relies on (tools/try_linux_packages.sh)."""
    import app
    listened: list = []

    def listen(stop, _report):
        if breaks:
            raise CaptureError("network", breaks)
        listened.append(stop.wait(20))
        return {"frames": 0}
    monkeypatch.setattr(session.ops, "prepare", lambda _op, _args: listen)
    monkeypatch.setenv("NETSENTINEL_NET_HELPER", "1")
    with pytest.raises(SystemExit) as end:
        app._smoke_listen(0.3)
    printed = capsys.readouterr()
    assert (end.value.code, (printed.err if code else printed.out).strip()) == (code, said)
    assert listened == ([] if breaks else [True]), "it listened, and was told to stop"


def test_the_start_check_names_what_is_missing(monkeypatch, capsys):
    import app
    monkeypatch.setenv("NETSENTINEL_NET_HELPER", "1")
    with pytest.raises(SystemExit) as end:
        app._smoke_listen(0.3)
    assert end.value.code == 1 and f"FAILED: {nh.state()}" in capsys.readouterr().err


def test_the_ops_of_the_window_are_those_of_the_helper():
    assert set(ops.HELPER_OPS) == {"arp_sweep", "dhcp_discover", "listen", "ping", "tcp_syn"}
