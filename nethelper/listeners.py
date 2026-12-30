"""
Listening: the frames that pass by, as facts. What is said in them stays with their sender and receiver.

ARP, STP, LLDP, DNS and DHCP are rare, so each frame is a fact, told at once. Traffic is counted, and the
counters are told once a second. What came in too fast to be read is told as `missed`: a page must not
call a network quiet because the PC could not keep up (RULE-SURF1).
"""
from __future__ import annotations

import threading
import time
from typing import Callable, Dict, List

from nethelper import frames
from nethelper.adapter import COUNTED, FrameLink

_EVENTS: Dict[str, Callable] = {"arp": frames.arp, "stp": frames.bridge, "lldp": frames.bridge,
                                "dns": frames.dns, "dhcp": frames.dhcp}
KINDS = (*_EVENTS, *COUNTED)

_LOOK_S = 0.2                       # how soon a stop is noticed
_MOST_FACTS_A_MESSAGE = 200
_MOST_EVENTS_A_SECOND = 2000
_MOST_COUNTERS = 4096


def listen(link: FrameLink, what: str, seconds: float, stop: threading.Event, report: Callable[..., None]) -> dict:
    """report(facts, missed=number of frames that could not be read, seconds=how long was counted).

    The seconds come with counters only, once a second, also when nothing came by: bytes by seconds is a rate.
    Facts of "frames": [sender MAC, receiver MAC, frames, bytes].
    Facts of "flows": [sender MAC, receiver MAC, sender, receiver, "tcp" | "udp" | "other", port, port,
    frames, bytes, connections opened]. The others: see frames.py.
    """
    read_event = _EVENTS.get(what)
    counters: Dict[tuple, List[int]] = {}
    begin = second = time.perf_counter()
    seen = missed = events = 0

    def tell(facts: List[list], seconds: float = 0.0) -> None:
        nonlocal missed
        while facts or missed or seconds:
            now, facts = facts[:_MOST_FACTS_A_MESSAGE], facts[_MOST_FACTS_A_MESSAGE:]
            report(now, missed=missed, seconds=0.0 if facts else round(seconds, 3))
            missed, seconds = 0, seconds if facts else 0.0

    def tell_counters(seconds: float = 0.0) -> None:
        tell([[*who, *numbers] for who, numbers in counters.items()], seconds)
        counters.clear()

    while not stop.is_set() and time.perf_counter() - begin < seconds:
        batch = link.read(_LOOK_S)
        seen += len(batch)
        if read_event is not None:
            facts = [said for said in (read_event(frame) for frame, _size in batch) if said]
            room = max(0, _MOST_EVENTS_A_SECOND - events)
            events += len(facts)
            missed += max(0, len(facts) - room)
            tell(facts[:room])
        elif what == "frames":
            for frame, size in batch:
                if len(frame) >= 14:
                    numbers = counters.setdefault((frames.mac(frame[6:12]), frames.mac(frame[:6])), [0, 0])
                    numbers[0] += 1
                    numbers[1] += size
        else:
            for frame, size in batch:
                found = frames.flow(frame)
                if found:
                    numbers = counters.setdefault(found[0], [0, 0, 0])
                    numbers[0] += 1
                    numbers[1] += size
                    numbers[2] += found[1]
        now = time.perf_counter()
        if now - second >= 1.0:
            missed += link.lost()
            tell_counters(now - second if what in COUNTED else 0.0)
            second, events = now, 0
        elif len(counters) >= _MOST_COUNTERS:
            tell_counters()
    missed += link.lost() if seen else 0
    tell_counters(time.perf_counter() - second if what in COUNTED else 0.0)
    return {"frames": seen}
