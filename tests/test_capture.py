"""modules/capture.py: the one door to the network adapter. Works like the AsyncSniffer it replaced, so
utils_net.capture_failure() reads it as before."""
from __future__ import annotations

import threading
import time

import pytest

from modules import capture
from modules.utils_net import capture_failure
from nethelper.adapter import CaptureError


@pytest.fixture
def network(monkeypatch):
    """What nethelper does with a question, and what it was asked."""
    asked: list = []

    def use(job):
        monkeypatch.setattr(capture.ops, "prepare", lambda op, args: asked.append((op, args)) or job)
        return asked
    monkeypatch.setattr(capture.net_helper, "in_use", lambda: False)
    monkeypatch.setattr(capture, "missing", lambda: "")
    return use


def _until_stopped(stop, report):
    assert stop.wait(20)
    return {"frames": 0}


def test_each_fact_reaches_the_module_and_what_was_missed_is_counted(network):
    def job(stop, report):
        report([[1], [2]])
        report([[3]], missed=5, seconds=1.0)
        report([], missed=2, seconds=0.5)
        return _until_stopped(stop, report)
    asked, heard = network(job), []
    c = capture.Capture("arp", heard.append)
    c.start()
    while c.missed < 7:
        time.sleep(0.01)
    assert c.running and c.exception is None and heard == [[1], [2], [3]] and (c.missed, c.counted_s) == (7, 1.5)
    c.stop()
    assert not c.running and asked[0][0] == "listen" and asked[0][1]["what"] == "arp"


def test_it_listens_on_the_adapter_that_was_picked(network):
    asked = network(_until_stopped)
    c = capture.Capture("lldp", print, iface="eth7")
    c.start()
    c.stop()
    assert asked[0][1]["iface"] == "eth7"
    c = capture.Capture("lldp", print)
    c.start()
    c.stop()
    assert "iface" not in asked[1][1], "the best one is looked for"


def test_a_fact_that_a_module_chokes_on_does_not_end_the_capture(network):
    heard: list = []

    def judge(fact):
        heard.append(fact)
        if fact == [1]:
            raise ZeroDivisionError("oops")
    network(lambda stop, report: (report([[1], [2]]), _until_stopped(stop, report))[1])
    c = capture.Capture("arp", judge)
    c.start()
    while len(heard) < 2:
        time.sleep(0.01)
    assert c.running
    c.stop()


@pytest.mark.parametrize("code, detail", [("no_permission", "Operation not permitted"), ("no_driver", "Npcap is not installed"),
                                          ("network", "eth0: no such device"), ("gone", "")])
def test_a_capture_that_cannot_run_raises_nothing_and_says_why(network, code, detail):
    def job(_stop, _report):
        raise CaptureError(code, detail)
    network(job)
    c = capture.Capture("arp", print)
    c.start()
    c.join(2)
    assert capture_failure(c) == (detail or code) and c.exception.code == code and not c.running


def test_a_failure_is_told_once_and_ends_a_wait(network):
    def job(_stop, _report):
        time.sleep(0.2)
        raise CaptureError("network", "eth0 is down")
    network(job)
    told: list = []
    c = capture.Capture("frames", print, on_failure=told.append)
    c.start()
    begin = time.monotonic()
    assert c.wait(60, threading.Event()) == "eth0 is down" and time.monotonic() - begin < 30
    assert told == ["eth0 is down"]


def test_a_wait_lasts_as_long_as_it_should_or_until_the_stop(network):
    network(_until_stopped)
    c, stop = capture.Capture("frames", print), threading.Event()
    c.start()
    begin = time.monotonic()
    assert c.wait(0.3, stop) == "" and time.monotonic() - begin > 0.28
    threading.Timer(0.1, stop.set).start()
    assert c.wait(60, stop) == "" and time.monotonic() - begin < 30
    c.stop()


def test_a_stop_from_the_start_is_heard(network):
    """Start and Stop within a second, or a page left at once: the capture ran on, unseen."""
    def job(stop, _report):
        time.sleep(0.3)                     # it takes a while to open the adapter
        return {} if stop.wait(5) else pytest.fail("not stopped")
    network(job)
    c = capture.Capture("arp", print)
    c.start()
    c.stop()
    assert not c.running and c.exception is None


def test_a_stop_from_another_thread_in_the_middle_of_the_start(network, monkeypatch):
    """The window stops a worker whose thread is just about to start its capture."""
    network(_until_stopped)
    c = capture.Capture("arp", print)
    really = threading.Thread.start

    def start(thread):
        if thread.name == "capture-arp":
            c.stop()
        really(thread)
    monkeypatch.setattr(threading.Thread, "start", start)
    c.start()
    c.join(3)
    assert not c.running and c.exception is None


def test_a_stop_from_its_own_callback_does_not_wait_for_itself(network):
    network(lambda stop, report: (report([[1]]), _until_stopped(stop, report))[1])
    c = capture.Capture("arp", lambda _fact: c.stop())
    c.start()
    c.join(3)
    assert not c.running and c.exception is None


def test_it_goes_on_after_a_day(network):
    """One question lasts a day at most. A watch lasts as long as the app."""
    days: list = []

    def job(stop, report):
        days.append(1)
        return {} if len(days) < 3 else _until_stopped(stop, report)
    network(job)
    c = capture.Capture("frames", print)
    c.start()
    while len(days) < 3:
        time.sleep(0.01)
    assert c.running
    c.stop()


def test_the_dhcp_question_is_asked_once(network):
    asked = network(_until_stopped)
    c = capture.Capture("dhcp", print, ask=True)
    c.start()
    c.stop()
    assert asked[0][0] == "dhcp_discover" and "what" not in asked[0][1]


def test_one_question_and_its_answer(network):
    def job(_stop, report):
        report([["answer", "192.168.1.9", 80]])
        return {"probed": 1}
    asked, heard = network(job), []
    assert capture.ask("tcp_syn", on_fact=heard.append, hosts=["192.168.1.9"], ports="80") == {"probed": 1}
    assert asked == [("tcp_syn", {"hosts": ["192.168.1.9"], "ports": "80"})] and heard == [["answer", "192.168.1.9", 80]]


def test_an_ordinary_linux_account_asks_the_helper(monkeypatch):
    asked: list = []
    monkeypatch.setattr(capture, "missing", lambda: "")
    monkeypatch.setattr(capture.net_helper, "in_use", lambda: True)
    monkeypatch.setattr(capture.net_helper, "ask", lambda *a: asked.append(a[:2]) or {"probed": 0})
    monkeypatch.setattr(capture.ops, "prepare", lambda *_a: pytest.fail("not in the window's process"))
    assert capture.ask("tcp_syn", hosts=["192.168.1.9"], ports="80") == {"probed": 0}
    assert asked == [("tcp_syn", {"hosts": ["192.168.1.9"], "ports": "80"})]


# ── What is missing ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("driver, admin, expected", [(False, False, "no_driver"), (False, True, "no_driver"),
                                                     (True, False, "no_rights"), (True, True, "")])
@pytest.mark.parametrize("system", ["win32", "darwin"])
def test_on_windows_and_mac_it_is_the_driver_or_the_rights(monkeypatch, system, driver, admin, expected):
    monkeypatch.setattr(capture.sys, "platform", system)
    monkeypatch.setattr(capture.utils, "is_npcap_available", lambda: driver)
    monkeypatch.setattr(capture.utils, "is_admin", lambda: admin)
    assert capture.missing() == expected
    assert capture.has_rights() is admin


@pytest.mark.parametrize("helper, admin, state, expected", [
    (False, True, None, ""), (False, False, None, "no_rights"), (True, False, "ready", ""),
    (True, False, "ask_password", "ask_password"), (True, False, "join_group", "join_group")])
def test_on_linux_it_is_the_rights_or_what_the_helper_needs(monkeypatch, helper, admin, state, expected):
    monkeypatch.setattr(capture.sys, "platform", "linux")
    monkeypatch.setattr(capture.utils, "is_npcap_available", lambda: True)      # always so on Linux
    monkeypatch.setattr(capture.utils, "is_admin", lambda: admin)
    monkeypatch.setattr(capture.net_helper, "in_use", lambda: helper)
    monkeypatch.setattr(capture.net_helper, "state", lambda: state)
    assert capture.missing() == expected
    assert capture.has_rights() is (expected == "")


def test_no_thread_is_left_behind(network):
    network(_until_stopped)
    before = threading.active_count()
    for _ in range(5):
        c = capture.Capture("arp", print)
        c.start()
        c.stop()
    assert threading.active_count() == before
