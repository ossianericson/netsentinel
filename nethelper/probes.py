"""
Asking: which devices are there, which ports are open, who hands out addresses.

Each probe gets an open adapter, checked arguments, a stop signal and `report(facts)`. What it sends is
fixed here; a caller picks whom to ask, which ports and how fast, and nothing else.

The clock is perf_counter(): on Windows monotonic() moves in steps of 16 ms (RULE-WIN29), and at 5,000 packets a
second the next one is due after a fifth of a millisecond.
"""
from __future__ import annotations

import ipaddress
import os
import threading
import time
from typing import Callable, Dict, Iterable, List, Set, Tuple

from nethelper import frames
from nethelper.adapter import Adapter, CaptureError, EchoLink, FrameLink, ProbeLink

Report = Callable[..., None]

#: No real device: the question about DHCP servers is asked in its name.
DHCP_CLIENT = "de:ad:be:ef:ca:fe"
_SWEEP_PER_SECOND = 3000
_BURST_S = 0.01              # what a pace may send in one go
_LOOK_S = 0.1                # how soon a stop is noticed


class Pace:
    """So many a second, evenly. Time that was lost is not made up for."""

    def __init__(self, per_second: float) -> None:
        self._rate = per_second
        self._most = max(1.0, per_second * _BURST_S)
        self._ready, self._then = 1.0, time.perf_counter()

    def _count(self) -> None:
        now = time.perf_counter()
        self._ready = min(self._most, self._ready + (now - self._then) * self._rate)
        self._then = now

    def due(self) -> int:
        """How many may go now. They count as sent."""
        self._count()
        number = int(self._ready + 1e-6)
        self._ready -= number
        return number

    def wait(self) -> float:
        """Seconds until the next one."""
        self._count()
        return max(0.0, (1.0 - self._ready) / self._rate)


def _send_all(todo: Iterable, send: Callable, read: Callable[[float], None], pace: Pace, stop: threading.Event) -> int:
    """Send everything at its pace and read answers in between. Returns how many were sent."""
    waiting, sent = iter(todo), 0
    while not stop.is_set():
        for _ in range(pace.due()):
            item = next(waiting, None)
            if item is None:
                return sent
            send(item)
            sent += 1
        read(min(pace.wait(), _LOOK_S))
    return sent


# ── Who is there ──────────────────────────────────────────────────────────────

def arp_sweep(link: FrameLink, me: Adapter, net: ipaddress.IPv4Network, timeout_s: float,
              stop: threading.Event, report: Report) -> dict:
    """Ask every address of a network. A device that does not answer at once is asked a second time."""
    found: Dict[str, str] = {}

    def read(wait_s: float) -> None:
        for frame, _size in link.read(wait_s):
            said = frames.arp(frame)
            if said and said[0] == 2 and ipaddress.IPv4Address(said[2]) in net and said[1] != me.mac:
                found.setdefault(said[2], said[1])

    hosts = [str(host) for host in net.hosts() if str(host) != me.address]
    pace = Pace(_SWEEP_PER_SECOND)
    for _ in range(2):
        _send_all((h for h in hosts if h not in found),
                  lambda host: link.send(frames.arp_request(me.mac, me.address, host)), read, pace, stop)
        until = time.perf_counter() + timeout_s / 2
        while time.perf_counter() < until and not stop.is_set():
            read(min(until - time.perf_counter(), _LOOK_S))
    return {"devices": [[h, found[h]] for h in sorted(found, key=ipaddress.IPv4Address)]}


# ── Ports ─────────────────────────────────────────────────────────────────────

def _own_port() -> int:
    return 49152 + int.from_bytes(os.urandom(2), "big") % 16000


class _Answers:
    """Reads what came back and reports each (host, port) that was asked, once."""

    def __init__(self, link: ProbeLink, proto: int, sport: int, report: Report) -> None:
        self._link, self._proto, self._sport, self._report = link, proto, sport, report
        self._asked: Set[Tuple[str, int]] = set()
        self.known: Set[Tuple[str, int]] = set()

    def ask(self, host: str, port: int) -> None:
        self._asked.add((host, port))

    def read(self, wait_s: float) -> None:
        facts: List[list] = []
        for packet in self._link.read(wait_s):
            refused = frames.refusal(packet)
            if refused:
                if (refused.proto, refused.sport) == (self._proto, self._sport):
                    self._note(refused.dst, refused.dport, ["refused", refused.dst, refused.dport, refused.type,
                                                            refused.code], facts)
            elif self._proto == frames.TCP:
                said = frames.tcp_answer(packet)
                if said and said.dport == self._sport:
                    self._note(said.src, said.sport, ["answer", said.src, said.sport, said.flags, said.window, said.ttl,
                                                      said.dont_fragment, said.options], facts)
            else:
                answer = frames.udp_answer(packet)
                if answer and answer[2] == self._sport:
                    self._note(answer[0], answer[1], ["answer", answer[0], answer[1]], facts)
        if facts:
            self._report(facts)

    def _note(self, host: str, port: int, fact: list, facts: List[list]) -> None:
        if (host, port) in self._asked and (host, port) not in self.known:
            self.known.add((host, port))
            facts.append(fact)


def tcp_syn(open_link: Callable[[int], ProbeLink], my_address: Callable[[str], str], hosts: List[str],
            ports: Iterable[int], pps: float, timeout_s: float, os_probe: bool,
            stop: threading.Event, report: Report) -> dict:
    """Ask for a connection and never make one. Facts: ["answer", host, port, flags, window, TTL, DF, options]
    or ["refused", host, port, ICMP type, ICMP code]. No fact is no answer."""
    sport = _own_port()
    link = open_link(sport)
    try:
        answers = _Answers(link, frames.TCP, sport, report)
        me: Dict[str, str] = {}
        for host in hosts:
            try:
                me[host] = my_address(host)
            except CaptureError:
                if len(hosts) == 1:
                    raise            # no way there. Of several, the others can still be asked

        def send(probe: Tuple[int, str]) -> None:
            port, host = probe
            answers.ask(host, port)
            number = int.from_bytes(os.urandom(4), "big")
            link.send(host, frames.TCP, frames.tcp_syn(me[host], host, sport, port, number, os_probe))

        pace = Pace(pps)
        sent = _send_all(((port, host) for port in ports for host in me), send, answers.read, pace, stop)
        # The gap after the last one belongs to the pace: a slow scan is a row of calls with one port each.
        until = time.perf_counter() + max(timeout_s if len(answers.known) < sent else 0.0, 1 / pps)
        while time.perf_counter() < until and not stop.is_set():
            answers.read(min(until - time.perf_counter(), _LOOK_S))
            if len(answers.known) == sent and pace.wait() <= 0:
                break
        return {"probed": sent}
    finally:
        link.close()


def udp_probe(open_link: Callable[[int], ProbeLink], my_address: Callable[[str], str], host: str,
              ports: List[int], timeout_s: float, stop: threading.Event, report: Report) -> dict:
    """An empty datagram for every port, and a second one where nothing came back. Facts as in tcp_syn()."""
    sport = _own_port()
    link = open_link(sport)
    try:
        answers, me = _Answers(link, frames.UDP, sport, report), my_address(host)

        def send(port: int) -> None:
            answers.ask(host, port)
            link.send(host, frames.UDP, frames.udp(me, host, sport, port))

        sent = 0
        for again in range(2):
            silent = [port for port in ports if (host, port) not in answers.known]
            number = _send_all(silent, send, answers.read, Pace(1000), stop)
            sent = sent if again else number
            until = time.perf_counter() + timeout_s
            while time.perf_counter() < until and not stop.is_set() and len(answers.known) < sent:
                answers.read(min(until - time.perf_counter(), _LOOK_S))
        return {"probed": sent}
    finally:
        link.close()


# ── Who hands out addresses ───────────────────────────────────────────────────

def dhcp_discover(link: FrameLink, me: Adapter, seconds: float, stop: threading.Event, report: Report) -> dict:
    """Ask for an address in the name of a device that does not exist, and listen to all DHCP on the way.
    Facts: frames.dhcp()."""
    number = int.from_bytes(os.urandom(4), "big")
    refused: List[CaptureError] = []
    for sender in (DHCP_CLIENT, me.mac):       # some Wi-Fi drivers send nothing for a sender but the adapter itself
        try:
            link.send(frames.dhcp_discover(DHCP_CLIENT, number, sender))
        except CaptureError as exc:
            refused.append(exc)
    if len(refused) == 2:
        raise refused[-1]
    heard, until = 0, time.perf_counter() + seconds
    while time.perf_counter() < until and not stop.is_set():
        facts = [said for said in (frames.dhcp(frame) for frame, _size in link.read(min(until - time.perf_counter(), _LOOK_S)))
                 if said and said[0] != DHCP_CLIENT and not (said[0] == me.mac and said[2] == 1)]
        if facts:
            heard += len(facts)
            report(facts)
    return {"packets": heard}


def ping(link: EchoLink, count: int, data: bytes, timeout_s: float, stop: threading.Event, report: Report) -> dict:
    """One echo a second, as the program ping does it. A fact is its number, milliseconds, and the TTL of the answer."""
    begin = last = time.perf_counter()
    sent, waiting = 0, set()
    while not stop.is_set():
        now = time.perf_counter()
        if sent < count and now >= begin + sent:
            sent, last = sent + 1, now
            waiting.add(sent)
            link.send(sent, data)
            continue
        until = begin + sent if sent < count else last + timeout_s
        if sent == count and (not waiting or now >= until):
            break
        for number, ms, ttl in link.read(min(until - now, _LOOK_S)):
            if number in waiting:
                waiting.remove(number)
                report([[number, ms, ttl]])
    return {"sent": sent}
