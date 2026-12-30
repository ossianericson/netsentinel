"""nethelper/session.py: one JSON object per line. The caller is another program, so it can say anything."""
from __future__ import annotations

import json
import os
import random
import sys
import threading
import time

import pytest

if not sys.platform.startswith("linux"):
    pytest.skip("the helper is for Linux", allow_module_level=True)

from nethelper import PROTOCOL, ops, session  # noqa: E402
from nethelper.adapter import CaptureError  # noqa: E402


class _Caller:
    """The other end of two pipes."""

    def __init__(self):
        there, self._to = os.pipe()
        self._from, back = os.pipe()
        self.session = session.Session(there, back)
        self.thread = threading.Thread(target=self._run, args=(there, back), daemon=True)
        self.thread.start()
        self._lines = os.fdopen(self._from, encoding="utf-8")
        self.hello = self.hear()

    def _run(self, there, back):
        try:
            self.session.run()
        finally:
            os.close(back)
            os.close(there)

    def say(self, what) -> None:
        os.write(self._to, (what if isinstance(what, bytes) else json.dumps(what).encode()) + b"\n")

    def hear(self) -> dict:
        line = self._lines.readline()
        return json.loads(line) if line else {}

    def hang_up(self) -> None:
        if self._to is not None:
            os.close(self._to)
            self._to = None


@pytest.fixture
def jobs(monkeypatch):
    """Instead of the real questions: jobs that do as they are told."""
    running: list = []

    def count(stop, report):
        report([[1], [2]])
        report([[3]], missed=4)
        return {"frames": 3}

    def wait(stop, report):
        running.append(stop)
        assert stop.wait(20)
        return {"frames": 0}

    def fail(exc):
        def job(_stop, _report):
            raise exc
        return job
    kinds = {"count": count, "wait": wait, "permission": fail(CaptureError("no_permission", "no right")),
             "gone": fail(CaptureError("network", "eth0 is down")), "bug": fail(ZeroDivisionError("oops"))}

    def prepare(op, args):
        if op == "arp_sweep":
            raise ops.Refused("net: this computer is not in it")
        return kinds[args["do"]]
    monkeypatch.setattr(session.ops, "prepare", prepare)
    monkeypatch.setattr(session.ops.link, "adapters", lambda: [])
    return running


@pytest.fixture
def caller(jobs):
    caller = _Caller()
    yield caller
    caller.hang_up()
    caller.thread.join(5)
    assert not caller.thread.is_alive()


def test_it_introduces_itself(caller):
    assert caller.hello == {"helper": "NetSentinel", "protocol": PROTOCOL, "ops": sorted(ops.HELPER_OPS), "interfaces": [],
                            "listens": session.link_linux.allowed()}


def test_a_question_its_facts_and_the_end(caller):
    caller.say({"id": 7, "op": "listen", "args": {"do": "count"}})
    assert [caller.hear() for _ in range(3)] == [
        {"id": 7, "ev": "data", "facts": [[1], [2]], "missed": 0, "seconds": 0.0},
        {"id": 7, "ev": "data", "facts": [[3]], "missed": 4, "seconds": 0.0},
        {"id": 7, "ev": "done", "result": {"frames": 3}}]


@pytest.mark.parametrize("do, code, detail", [
    ("permission", "no_permission", "no right"), ("gone", "network", "eth0 is down"), ("bug", "internal", "ZeroDivisionError")])
def test_a_failure_has_a_code_and_never_a_trace(caller, do, code, detail):
    caller.say({"id": 1, "op": "listen", "args": {"do": do}})
    assert caller.hear() == {"id": 1, "ev": "error", "code": code, "detail": detail}


@pytest.mark.parametrize("line, id_", [
    (b"", None), (b"no json", None), (b"[1,2]", None), (b"{", None), (b"\xff\xfe", None), (b"null", None),
    (b'{"id":1}', 1), (b'{"id":1,"op":"shell","args":{}}', 1), (b'{"id":1,"op":"udp_probe","args":{}}', 1),
    (b'{"id":1,"op":"listen","args":[]}', 1), (b'{"id":0,"op":"listen","args":{}}', None),
    (b'{"id":"1","op":"listen"}', None), (b'{"id":true,"op":"listen"}', None), (b'{"id":1e3,"op":"listen"}', None),
    (b'{"id":99999999999,"op":"listen"}', None), (b'{"id":1,"op":"arp_sweep","args":{}}', 1),
    (b"[" * 9000, None),
])
def test_nonsense_is_a_bad_request(caller, line, id_):
    caller.say(line)
    said = caller.hear()
    assert (said["id"], said["ev"], said["code"]) == (id_, "error", "bad_request")
    caller.say({"id": 5, "op": "listen", "args": {"do": "count"}})
    assert caller.hear()["id"] == 5, "and the conversation goes on"


def test_a_line_without_an_end_ends_the_conversation(caller):
    os.write(caller._to, b"x" * (session.LONGEST_LINE + 2))
    assert caller.hear()["code"] == "bad_request"
    assert caller.hear() == {}


def test_a_job_can_be_cancelled(caller, jobs):
    caller.say({"id": 3, "op": "listen", "args": {"do": "wait"}})
    while not jobs:
        time.sleep(0.01)
    caller.say({"id": 4, "op": "cancel"})           # not running: nothing happens
    caller.say({"id": 3, "op": "cancel"})
    assert caller.hear() == {"id": 3, "ev": "done", "result": {"frames": 0}}


def test_one_number_is_one_job(caller):
    caller.say({"id": 3, "op": "listen", "args": {"do": "wait"}})
    caller.say({"id": 3, "op": "listen", "args": {"do": "wait"}})
    assert caller.hear()["code"] == "bad_request"


def test_only_so_many_jobs_at_a_time(caller, jobs):
    for n in range(1, session.MOST_JOBS + 2):
        caller.say({"id": n, "op": "listen", "args": {"do": "wait"}})
    assert caller.hear() == {"id": session.MOST_JOBS + 1, "ev": "error", "code": "busy", "detail": "too many questions at a time"}


def test_the_dhcp_question_is_not_asked_all_the_time(caller, monkeypatch):
    """It makes every DHCP server on the network answer, so a program that repeats it is a nuisance."""
    monkeypatch.setattr(session, "_last_dhcp", [0.0])
    for n in (1, 2):
        caller.say({"id": n, "op": "dhcp_discover", "args": {"do": "count"}})
    said = [caller.hear() for _ in range(4)]
    assert [m["code"] for m in said if m["ev"] == "error"] == ["busy"]


def test_the_caller_hangs_up_and_every_job_ends(caller, jobs):
    for n in (1, 2, 3):
        caller.say({"id": n, "op": "listen", "args": {"do": "wait"}})
    while len(jobs) < 3:
        time.sleep(0.01)
    caller.hang_up()
    caller.thread.join(20)
    assert not caller.thread.is_alive()
    assert all(stop.is_set() for stop in jobs)


def test_a_caller_that_stops_reading_and_dies_leaves_no_job(jobs):
    caller = _Caller()
    caller.say({"id": 1, "op": "listen", "args": {"do": "wait"}})
    while not jobs:
        time.sleep(0.01)
    caller._lines.close()                             # nobody reads any more
    caller.say({"id": 2, "op": "listen", "args": {"do": "count"}})
    caller.thread.join(5)
    assert not caller.thread.is_alive() and jobs[0].is_set()


def test_ten_thousand_lines_of_noise(caller, monkeypatch):
    prepared: list = []
    monkeypatch.setattr(session.ops, "prepare", lambda op, args: prepared.append(op) or (lambda *_a: {}))
    rng, words = random.Random(7), [b'{"id":', b"1", b',"op":', b'"listen"', b"}", b"[", b'"', b"\\u00", b"\x00", b"null", b"-1e999", b","]

    def talk():
        for _ in range(10_000):
            caller.say(b"".join(rng.choice(words) for _ in range(rng.randrange(9))).replace(b"\n", b""))
        caller.say({"id": 77, "op": "cancel"})
        caller.say({"id": 78, "op": "nothing"})
    threading.Thread(target=talk, daemon=True).start()
    while caller.hear().get("id") != 78:
        pass
    assert set(prepared) <= {"listen"}
