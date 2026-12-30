"""nethelper/listeners.py: what is reported of the frames that pass by, how often, and what got lost."""
from __future__ import annotations

import threading

import pytest

from nethelper import listeners

scapy = pytest.importorskip("scapy.all")

ME, YOU = "02:00:00:00:00:10", "02:00:00:00:00:20"


class _Clock:
    def __init__(self):
        self.now, self.counted = 50.0, []


class _Wire:
    """Hands over one batch per read. Each read takes a tenth of a second."""

    def __init__(self, clock, batches, lost=()):
        self.clock, self.batches, self.drops = clock, list(batches), list(lost)

    def read(self, _wait_s):
        self.clock.now += 0.1
        return self.batches.pop(0) if self.batches else []

    def lost(self):
        return self.drops.pop(0) if self.drops else 0


@pytest.fixture
def clock(monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(listeners.time, "perf_counter", lambda: clock.now)
    return clock


def _listen(clock, what, batches, seconds=3.0, lost=(), stop=None):
    said: list = []
    wire = _Wire(clock, batches, lost)
    done = listeners.listen(wire, what, seconds, stop or threading.Event(),
                            lambda facts, missed=0, seconds=0.0: (clock.counted.append(seconds), said.append(
                                (round(clock.now - 50, 1), facts, missed)) if facts or missed else None))
    return done, said


def _frame(packet, size=None):
    raw = bytes(packet)
    return raw, size or len(raw)


def _tcp(sport, dport, flags="A", src=ME, dst=YOU):
    return scapy.Ether(src=src, dst=dst) / scapy.IP(src="10.0.0.2", dst="1.1.1.1") / scapy.TCP(sport=sport, dport=dport, flags=flags)


def test_single_events_are_told_at_once(clock):
    arp = _frame(scapy.Ether(src=ME) / scapy.ARP(op=2, hwsrc=ME, psrc="10.0.0.2", pdst="10.0.0.1"))
    done, said = _listen(clock, "arp", [[], [arp], [], [arp, arp]])
    fact = [2, ME, "10.0.0.2", "10.0.0.1", ME]
    assert said == [(0.2, [fact], 0), (0.4, [fact, fact], 0)]
    assert done == {"frames": 3}


def test_traffic_is_counted_and_told_once_a_second(clock):
    batch = [_frame(_tcp(5000, 443, "S"), 74), _frame(_tcp(5000, 443), 1514), _frame(_tcp(443, 5000, src=YOU, dst=ME), 60)]
    done, said = _listen(clock, "flows", [batch] * 12)
    out, back = [ME, YOU, "10.0.0.2", "1.1.1.1", "tcp", 5000, 443], [YOU, ME, "10.0.0.2", "1.1.1.1", "tcp", 443, 5000]
    first = {tuple(f[:7]): f[7:] for f in said[0][1]}
    assert first == {tuple(out): [20, 15880, 10], tuple(back): [10, 600, 0]}, "frames, bytes, opened"
    total = [sum(f[8] for _t, facts, _m in said for f in facts), sum(f[7] for _t, facts, _m in said for f in facts)]
    assert total == [12 * (74 + 1514 + 60), 36] and done == {"frames": 36}


def test_frames_are_counted_by_sender_and_receiver(clock):
    stp = scapy.Dot3(dst="01:80:c2:00:00:00", src=ME) / scapy.LLC() / scapy.STP()
    _done, said = _listen(clock, "frames", [[_frame(stp), _frame(_tcp(1, 2), 900), (b"short", 5)]])
    assert sorted(said[0][1]) == [[ME, "01:80:c2:00:00:00", 1, len(bytes(stp))], [ME, YOU, 1, 900]]


def test_the_rest_is_told_at_the_end(clock):
    _done, said = _listen(clock, "frames", [[_frame(_tcp(1, 2), 900)]], seconds=0.3)
    assert said == [(pytest.approx(0.3, abs=0.11), [[ME, YOU, 1, 900]], 0)]


def test_what_the_kernel_dropped_is_told_with_the_next_facts_or_alone(clock):
    """"Nothing seen" and "too much to see" must not look the same (RULE-SURF1)."""
    _done, said = _listen(clock, "frames", [[_frame(_tcp(1, 2), 900)]], lost=[7, 0, 5], seconds=3.05)
    assert [(facts != [], missed) for _t, facts, missed in said] == [(True, 7), (False, 5)]


def test_a_busy_network_comes_in_messages_of_bounded_size(clock):
    many = [_frame(_tcp(n, 443)) for n in range(1, 1001)]
    _done, said = _listen(clock, "flows", [many])
    assert [len(facts) for _t, facts, _m in said] == [200] * 5
    assert len({tuple(f) for _t, facts, _m in said for f in facts}) == 1000


def test_more_talkers_than_fit_are_told_early_not_forgotten(clock, monkeypatch):
    monkeypatch.setattr(listeners, "_MOST_COUNTERS", 300)
    batches = [[_frame(_tcp(n, 443)) for n in range(k * 200 + 1, k * 200 + 201)] for k in range(5)]
    _done, said = _listen(clock, "flows", batches)
    assert sum(f[7] for _t, facts, _m in said for f in facts) == 1000
    assert said[0][0] < 1.0


def test_a_flood_of_single_events_is_cut_and_said_so(clock):
    """A looped cable makes a hundred thousand ARP frames a second. The window cannot take them all."""
    arp = _frame(scapy.Ether(src=ME) / scapy.ARP(op=1, hwsrc=ME, psrc="10.0.0.2"))
    _done, said = _listen(clock, "arp", [[arp] * 500] * 10, seconds=1.05)
    told = sum(len(facts) for _t, facts, _m in said)
    assert told == listeners._MOST_EVENTS_A_SECOND and told + sum(m for *_x, m in said) == 5000


def test_a_stop_ends_it(clock):
    stop = threading.Event()
    stop.set()
    assert _listen(clock, "arp", [[]] * 50, seconds=100, stop=stop) == ({"frames": 0}, [])


@pytest.mark.parametrize("what", ["stp", "lldp", "dns", "dhcp"])
def test_every_kind_reads_its_frames(clock, what):
    ether, ip = scapy.Ether(src=ME, dst=YOU), scapy.IP(src="10.0.0.2", dst="10.0.0.1")
    frame = {"stp": scapy.Dot3(dst="01:80:c2:00:00:00", src=ME) / scapy.LLC(dsap=0x42, ssap=0x42) / scapy.STP(),
             "lldp": scapy.Ether(dst="01:80:c2:00:00:0e", src=ME, type=0x88cc) / b"\x02\x07\x04abcdef",
             "dns": ether / ip / scapy.UDP(dport=53) / scapy.DNS(qd=scapy.DNSQR(qname="a.b")),
             "dhcp": ether / ip / scapy.UDP(sport=68, dport=67) / scapy.BOOTP() / scapy.DHCP(options=[("message-type", 3), "end"])}[what]
    _done, said = _listen(clock, what, [[_frame(frame), (b"\x00" * 13, 13)]])
    assert len(said) == 1 and len(said[0][1]) == 1 and ME in said[0][1][0]


@pytest.mark.parametrize("batches", [[], [[_frame(_tcp(n, 443)) for n in range(500)]] * 7])
def test_the_seconds_add_up_to_the_time_that_was_counted(clock, batches):
    """A rate is bytes by time. The time has to be exact, also of a second in which nothing came by: a window
    of five seconds holds four or five or six of these messages."""
    _listen(clock, "flows", batches, seconds=3.55)
    assert sum(clock.counted) == pytest.approx(3.6, abs=0.01)
    assert len([s for s in clock.counted if s]) == 4, "three whole seconds and the rest"


def test_single_events_carry_no_time(clock):
    arp = _frame(scapy.Ether(src=ME) / scapy.ARP(op=2, hwsrc=ME, psrc="10.0.0.2"))
    _listen(clock, "arp", [[arp]] * 20)
    assert set(clock.counted) == {0.0}
