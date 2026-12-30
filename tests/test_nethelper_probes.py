"""nethelper/probes.py: what is asked, how fast, and which answers count. The adapter is a stand-in."""
from __future__ import annotations

import random
import socket
import struct
import threading

import pytest

from nethelper import frames, probes
from nethelper.adapter import Adapter, CaptureError

ME = Adapter("eth0", "02:00:00:00:00:10", "192.168.1.10", 24, True)


class _Clock:
    now = 1000.0


class _Net:
    """An adapter in a network of our own. Waiting takes no real time."""

    def __init__(self, clock, answer=lambda sent: []):
        self.clock, self.answer, self.sent, self.waiting, self.closed = clock, answer, [], [], False

    def send(self, *what):
        self.sent.append((self.clock.now, *what))
        self.waiting += self.answer(what)

    def read(self, wait_s):
        found, self.waiting = self.waiting, []
        if not found:
            self.clock.now += max(wait_s, 1e-6)
        return found

    def close(self):
        self.closed = True


@pytest.fixture
def clock(monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(probes.time, "perf_counter", lambda: clock.now)
    return clock


def _run(job, *args, stop=None):
    facts: list = []
    done = job(*args, stop=stop or threading.Event(), report=lambda new, **_more: facts.extend(new))
    return done, facts


# ── Who is there ──────────────────────────────────────────────────────────────

def _arp_answer(address, mac, op=2):
    raw = (struct.pack("!HHBBH", 1, 0x800, 6, 4, op) + frames.raw_mac(mac) + socket.inet_aton(address)
           + frames.raw_mac(ME.mac) + socket.inet_aton(ME.address))
    return frames.ethernet(ME.mac, mac, frames.ARP, raw), 60


def test_a_sweep_asks_everybody_and_a_second_time_who_did_not_answer(clock):
    """A phone on Wi-Fi misses a broadcast now and then."""
    asked: dict = {}

    def answer(sent):
        who = socket.inet_ntoa(sent[0][38:42])
        asked[who] = asked.get(who, 0) + 1
        there = {"192.168.1.1": 1, "192.168.1.7": 2}.get(who)       # .7 hears only the second question
        return [_arp_answer(who, f"a0:00:00:00:00:{who.split('.')[-1].zfill(2)}")] if there == asked[who] else []
    net = _Net(clock, answer)
    done, _facts = _run(probes.arp_sweep, net, ME, ME.network, 2.0)
    assert done == {"devices": [["192.168.1.1", "a0:00:00:00:00:01"], ["192.168.1.7", "a0:00:00:00:00:07"]]}
    assert len(asked) == 253 and ME.address not in asked
    assert asked["192.168.1.1"] == 1 and asked["192.168.1.99"] == 2


def test_a_sweep_believes_only_answers_from_this_network(clock):
    def answer(sent):
        if socket.inet_ntoa(sent[0][38:42]) != "192.168.1.1":
            return []
        return [_arp_answer("10.0.0.1", "a0:00:00:00:00:01"), _arp_answer("192.168.1.2", "a0:00:00:00:00:02", op=1),
                _arp_answer("192.168.1.3", "a0:00:00:00:00:03"), _arp_answer("192.168.1.3", "b0:00:00:00:00:03"),
                (b"\x00" * 20, 20)]
    done, _facts = _run(probes.arp_sweep, _Net(clock, answer), ME, ME.network, 1.0)
    assert done["devices"] == [["192.168.1.3", "a0:00:00:00:00:03"]], "the first answer counts, a question is none"


def test_a_sweep_can_be_stopped(clock):
    stop = threading.Event()
    net = _Net(clock, lambda _sent: stop.set() or [] if len(net.sent) == 40 else [])
    _run(probes.arp_sweep, net, ME, ME.network, 5.0, stop=stop)
    assert len(net.sent) == 40


# ── Ports ─────────────────────────────────────────────────────────────────────

def _tcp_answer(host, sport, dport, flags):
    segment = struct.pack("!HHIIBBHHH", sport, dport, 0, 0, 0x60, flags, 29200, 0, 0) + b"\x02\x04\x05\xb4"
    return frames.ipv4(host, ME.address, frames.TCP, segment)


def _device(ports, refused=()):
    """Answers every SYN: open, closed, or refused by a firewall on the way."""
    def answer(sent):
        host, _proto, segment = sent
        ours, port = struct.unpack_from("!HH", segment)
        if port in refused:
            quoted = frames.ipv4(ME.address, host, frames.TCP, segment)[:28]
            return [frames.ipv4("192.168.1.1", ME.address, frames.ICMP, bytes([3, 13]) + bytes(6) + quoted)]
        if port in ports:
            return [_tcp_answer(host, port, ours, 0x12 if ports[port] == "open" else 0x14)]
        return []
    return answer


def _scan(net, hosts, ports, pps=500.0, timeout=1.0, os_probe=False, stop=None):
    return _run(probes.tcp_syn, lambda _port: net, lambda _host: ME.address, hosts, ports, pps, timeout, os_probe, stop=stop)


def test_every_port_gets_its_own_answer(clock):
    net = _Net(clock, _device({22: "open", 80: "closed"}, refused=(443,)))
    done, facts = _scan(net, ["192.168.1.9"], [22, 80, 443, 8080])
    assert done == {"probed": 4}
    assert facts == [["answer", "192.168.1.9", 22, 0x12, 29200, 64, False, ["MSS"]],
                     ["answer", "192.168.1.9", 80, 0x14, 29200, 64, False, ["MSS"]],
                     ["refused", "192.168.1.9", 443, 3, 13]]


def test_answers_that_nobody_asked_for_do_not_count(clock):
    def answer(sent):
        host, _proto, segment = sent
        ours, port = struct.unpack_from("!HH", segment)
        return [_tcp_answer("192.168.1.66", port, ours, 0x12), _tcp_answer(host, port, ours ^ 1, 0x12),
                _tcp_answer(host, 9999, ours, 0x12), _tcp_answer(host, port, ours, 0x14), _tcp_answer(host, port, ours, 0x12)]
    _done, facts = _scan(_Net(clock, answer), ["192.168.1.9"], [22])
    assert [f[1:4] for f in facts] == [["192.168.1.9", 22, 0x14]], "the first real answer, once"


def test_several_hosts_take_turns(clock):
    net = _Net(clock, _device({80: "open"}))
    done, facts = _scan(net, ["192.168.1.8", "192.168.1.9"], [80, 443])
    assert done == {"probed": 4} and [f[1:3] for f in facts] == [["192.168.1.8", 80], ["192.168.1.9", 80]]
    assert [(what[1], struct.unpack_from("!HH", what[3])[1]) for what in net.sent] == [
        ("192.168.1.8", 80), ("192.168.1.9", 80), ("192.168.1.8", 443), ("192.168.1.9", 443)]


def test_of_several_hosts_one_without_a_way_does_not_stop_the_others(clock):
    def my_address(host):
        if host.startswith("10."):
            raise CaptureError("network", f"no way to {host}")
        return ME.address
    net = _Net(clock, _device({80: "open"}))

    def scan(hosts):
        return _run(probes.tcp_syn, lambda _port: net, my_address, hosts, [80], 500.0, 1.0, False)
    done, facts = scan(["10.1.1.1", "192.168.1.9"])
    assert done == {"probed": 1} and [f[1] for f in facts] == ["192.168.1.9"]
    with pytest.raises(CaptureError):
        scan(["10.1.1.1"])


@pytest.mark.parametrize("answers", [True, False])
@pytest.mark.parametrize("pps", [150, 5000])
def test_the_pace_is_kept_whether_answers_come_or_not(clock, answers, pps):
    """The first version slept until the next answer, not until the next packet: 65,535 ports in 0.6 s."""
    net = _Net(clock, _device({p: "closed" for p in range(1, 20_001)} if answers else {}))
    _scan(net, ["192.168.1.9"], range(1, 20_001), pps=pps)
    times = [what[0] for what in net.sent]
    assert len(times) == 20_000
    assert (times[-1] - times[0]) * pps / 20_000 == pytest.approx(1.0, rel=0.05)
    tenth = pps // 10
    fastest = min(times[i + tenth] - times[i] for i in range(0, len(times) - tenth, 7))
    assert fastest > 0.08, "no tenth of a second carries much more than its share"


def test_the_pace_does_not_go_by_a_clock_that_moves_in_steps(clock, monkeypatch):
    """Windows' monotonic() stands still for 16 ms and then jumps. By that clock a scan took half as long again."""
    monkeypatch.setattr(probes.time, "monotonic", lambda: clock.now // (1 / 64) / 64)
    net = _Net(clock)
    _scan(net, ["192.168.1.9"], range(1, 5001), pps=5000)
    assert net.sent[-1][0] - net.sent[0][0] == pytest.approx(1.0, rel=0.05)


def test_a_late_wake_up_does_not_send_all_that_was_missed_at_once(clock):
    net, dice = _Net(clock), random.Random(1)
    read = net.read

    def sleepy(wait_s):
        if 200 < len(net.sent) < 300 and dice.random() < 0.2:
            clock.now += 0.5
        return read(wait_s)
    net.read = sleepy
    _scan(net, ["192.168.1.9"], range(1, 2001), pps=1000)
    times = [what[0] for what in net.sent]
    assert max(sum(1 for t in times[i:i + 200] if t == times[i]) for i in range(0, 1800, 5)) <= 10


def test_a_very_slow_scan_keeps_its_gap_after_the_last_port_too(clock):
    """"Paranoid" sends one port per call: without the gap the next call would follow at once."""
    begin = clock.now
    _scan(_Net(clock, _device({22: "open"})), ["192.168.1.9"], [22], pps=0.1, timeout=1.0)
    assert clock.now - begin >= 10


def test_a_scan_that_is_stopped_says_how_far_it_came(clock):
    stop = threading.Event()
    net = _Net(clock, lambda _sent: stop.set() or [] if len(net.sent) == 25 else [])
    done, _facts = _scan(net, ["192.168.1.9"], range(1, 1001), stop=stop)
    assert done["probed"] == len(net.sent) and 25 <= len(net.sent) < 40


def test_the_probe_for_the_system_carries_its_options(clock):
    net = _Net(clock)
    _scan(net, ["192.168.1.9"], [80], os_probe=True)
    segment = net.sent[0][3]
    assert segment[12] >> 4 == 10 and segment[20:].hex() == "020405b40402080a000000000000000001030308"


# ── UDP ───────────────────────────────────────────────────────────────────────

def test_udp_asks_twice_and_tells_an_answer_from_a_refusal(clock):
    def answer(sent):
        host, _proto, data = sent
        ours, port = struct.unpack_from("!HH", data)
        if port == 161:
            return [frames.ipv4(host, ME.address, frames.UDP, frames.udp(host, ME.address, 161, ours, b"hi"))]
        if port in (53, 123):
            quoted = frames.ipv4(ME.address, host, frames.UDP, data)[:28]
            return [frames.ipv4(host, ME.address, frames.ICMP, bytes([3, 3 if port == 53 else 13]) + bytes(6) + quoted)]
        return []
    net = _Net(clock, answer)
    done, facts = _run(probes.udp_probe, lambda _port: net, lambda _h: ME.address, "192.168.1.9", [53, 123, 161, 500], 2.0)
    assert done == {"probed": 4}
    assert sorted(facts) == [["answer", "192.168.1.9", 161], ["refused", "192.168.1.9", 53, 3, 3],
                             ["refused", "192.168.1.9", 123, 3, 13]]
    ports = [struct.unpack_from("!HH", what[3])[1] for what in net.sent]
    assert ports == [53, 123, 161, 500, 500], "only the silent one is asked again"


# ── DHCP ──────────────────────────────────────────────────────────────────────

def test_the_dhcp_question_goes_out_in_both_ways_and_our_own_is_no_answer(clock):
    """With this PC as sender as well: a Wi-Fi access point drops a frame from a sender it does not know."""
    net = _Net(clock, lambda sent: [(sent[0], len(sent[0]))])      # the adapter hears itself
    done, facts = _run(probes.dhcp_discover, net, ME, 3.0)
    assert done == {"packets": 0} and facts == []
    assert [frames.mac(what[1][6:12]) for what in net.sent] == [probes.DHCP_CLIENT, ME.mac]
    assert all(frames.dhcp(what[1])[2] == 1 for what in net.sent)
    assert clock.now - net.sent[0][0] == pytest.approx(3.0, abs=0.3)


class _Choosy(_Net):
    """An adapter that sends nothing for the senders in `refused`."""

    def __init__(self, clock, refused, answer):
        super().__init__(clock, answer)
        self.refused = refused

    def send(self, *what):
        if frames.mac(what[0][6:12]) in self.refused:
            raise CaptureError("network", "send error: PacketSendPacket failed (31)")
        super().send(*what)


def _offer(_sent):
    boot = (struct.pack("!BBBBIHH", 2, 1, 6, 0, 1, 0, 0x8000) + bytes(4) + socket.inet_aton("192.168.1.77") + bytes(8)
            + frames.raw_mac(probes.DHCP_CLIENT) + bytes(10 + 192) + bytes.fromhex("63825363") + bytes([53, 1, 2, 255]))
    packet = frames.ipv4("192.168.1.1", "255.255.255.255", frames.UDP,
                         frames.udp("192.168.1.1", "255.255.255.255", 67, 68, boot))
    frame = frames.ethernet(frames.EVERYBODY, "a0:00:00:00:00:01", frames.IPV4, packet)
    return [(frame, len(frame))]


@pytest.mark.parametrize("refused", [probes.DHCP_CLIENT, ME.mac])
def test_a_driver_that_refuses_one_sender_still_asks_with_the_other(clock, refused):
    """Realtek's Wi-Fi driver on Windows sends no frame of a sender that is not the adapter itself."""
    net = _Choosy(clock, {refused}, _offer)
    done, facts = _run(probes.dhcp_discover, net, ME, 3.0)
    assert len(net.sent) == 1 and done == {"packets": 1} and facts[0][2] == 2


def test_a_dhcp_question_that_cannot_be_sent_at_all_is_an_error(clock):
    with pytest.raises(CaptureError):
        _run(probes.dhcp_discover, _Choosy(clock, {probes.DHCP_CLIENT, ME.mac}, _offer), ME, 3.0)


# ── Ping ──────────────────────────────────────────────────────────────────────

class _Echoes(_Net):
    """answer: {number: (seconds on the way, ttl)}"""

    def __init__(self, clock, answers):
        super().__init__(clock)
        self.answers = answers

    def send(self, number, data):
        self.sent.append((round(self.clock.now - 1000.0, 3), number, len(data)))
        if number in self.answers:
            way, ttl = self.answers[number]
            self.waiting.append((self.clock.now + way, number, ttl, way))

    def read(self, wait_s):
        here = [w for w in self.waiting if w[0] <= self.clock.now]
        self.waiting = [w for w in self.waiting if w not in here]
        if not here:
            soonest = min([w[0] for w in self.waiting], default=1e9)
            self.clock.now = min(soonest, self.clock.now + max(wait_s, 1e-6))
        return [(number, way * 1000, ttl) for _when, number, ttl, way in here]


def test_a_ping_asks_once_a_second_and_ends_with_the_last_answer(clock):
    link = _Echoes(clock, {1: (0.02, 64), 2: (0.03, 64), 3: (0.01, 64)})
    done, facts = _run(probes.ping, link, 3, b"x" * 56, 2.0)
    assert done == {"sent": 3} and link.sent == [(0.0, 1, 56), (1.0, 2, 56), (2.0, 3, 56)]
    assert [(n, round(ms, 1), ttl) for n, ms, ttl in facts] == [(1, 20.0, 64), (2, 30.0, 64), (3, 10.0, 64)]
    assert clock.now - 1000.0 == pytest.approx(2.01), "it does not wait any longer"


def test_a_ping_without_an_answer_takes_its_time_and_a_late_one_counts_once(clock):
    link = _Echoes(clock, {1: (1.5, 50)})
    link.answers[1] = (1.5, 50)
    done, facts = _run(probes.ping, link, 2, b"", 2.0)
    assert done == {"sent": 2} and facts == [[1, 1500.0, 50]]
    assert clock.now - 1000.0 == pytest.approx(3.0), "two seconds after the last question"


def test_a_ping_can_be_stopped(clock):
    stop = threading.Event()
    stop.set()
    done, facts = _run(probes.ping, _Echoes(clock, {}), 100, b"", 2.0, stop=stop)
    assert done == {"sent": 0} and facts == []
