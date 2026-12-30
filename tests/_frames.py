"""Packets for tests, as a module gets them in the app: bytes, read by nethelper into facts.

The tests build packets with scapy, the referee. It is in requirements-dev.txt; the app does not use it.
"""
from __future__ import annotations

import threading

from nethelper import listeners

_ANY_MAC, _OTHER_MAC = "02:00:00:00:00:aa", "02:00:00:00:00:bb"


class _Wire:
    """An adapter on which these frames come in, and then nothing more."""

    def __init__(self, batch, stop):
        self._batch, self._stop = batch, stop

    def read(self, _wait_s):
        batch, self._batch = self._batch, []
        if not batch:
            self._stop.set()
        return batch

    def lost(self):
        return 0


def frame(packet) -> bytes:
    """The bytes on the wire. A bare IP packet gets an Ethernet header."""
    if isinstance(packet, bytes):
        return packet
    from scapy.all import Dot3, Ether
    if not packet.haslayer(Ether) and not packet.haslayer(Dot3):
        packet = Ether(src=_ANY_MAC, dst=_OTHER_MAC) / packet
    return bytes(packet)


def facts(what: str, *packets) -> list:
    """What Capture(what, ...) hands over for these packets."""
    found: list = []
    stop = threading.Event()
    wire = _Wire([(f, len(f)) for f in map(frame, packets)], stop)
    listeners.listen(wire, what, 60, stop, lambda new, missed=0, seconds=0.0: found.extend(new))
    return found


def feed(*packets, missed: int = 0):
    """A stand-in for modules.capture.Capture that hands these packets over as soon as it starts."""
    class Feed:
        exception = thread = None
        running = False

        def __init__(self, what, on_fact, **_how):
            self.what, self._on_fact, self.missed, self.counted_s = what, on_fact, 0, 0.0
            self.telling = threading.Lock()

        def start(self):
            self.missed = missed
            for fact in facts(self.what, *packets):
                self._on_fact(fact)

        def stop(self, join=True):
            pass

        def join(self, timeout=None):
            pass

        def wait(self, seconds, stop):
            self.counted_s += seconds
            return ""
    return Feed


class DeadCapture:
    """A capture that could not start: start() is silent, and the reason is only in `exception`."""
    thread, running, missed, counted_s = None, False, 0, 0.0

    def __init__(self, *_what, on_failure=None, **_how):
        self.exception, self._on_failure = None, on_failure

    def start(self):
        self.exception = PermissionError("no capture rights")
        if self._on_failure is not None:
            self._on_failure("no capture rights")

    def stop(self, join=True):
        pass

    def join(self, timeout=None):
        pass

    def wait(self, _seconds, _stop):
        return "no capture rights"


SYN_ACK, RST_ACK = 0x12, 0x14


def network_says(replies, asked=None, wrong=None):
    """A stand-in for modules.capture.ask, for port questions. replies: {port: said}, or a function of the port.

    said: TCP flags, "open" (an answer to a datagram), (ICMP type, code), or a list with all that an answer
    shows: [flags, window, TTL, don't fragment, options]. A port without one stays silent.
    asked: a list that gets each question. wrong: an exception to raise.
    """
    from nethelper import ops

    def ask(op, stop=None, on_fact=lambda _fact: None, **args):
        if asked is not None:
            asked.append((op, args))
        if wrong is not None:
            raise wrong
        hosts, ports = args.get("hosts") or [args["host"]], ops.ports_from(args["ports"])
        for port in ports:
            said = replies(port) if callable(replies) else replies.get(port)
            for host in hosts if said else ():
                if isinstance(said, tuple):
                    on_fact(["refused", host, port, *said])
                elif isinstance(said, list):
                    on_fact(["answer", host, port, *said])
                else:
                    on_fact(["answer", host, port] + ([] if said == "open" else [said, 64240, 64, True, ["MSS"]]))
        return {"probed": len(ports) * len(hosts)}
    return ask
