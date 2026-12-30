"""
Module — Live protocol feed for Protocol Visualizer "Live Mode" (Phase A5).

Listens for one protocol (ARP or DNS) and emits normalized ``LiveFrameEvent``
objects. Like the ``ARPSniffer`` in modules/arp_monitor.py, but it runs until
``stop()`` is called rather than for a fixed duration — Live Mode is a
user-toggled stream, not a scan with a bounded window.

Rate-limited to <=4 events/sec so the canvas stays readable; events beyond
that in the same 1s window are dropped and counted (``overflow_count``).
Listening needs a driver or a right (modules/capture.py). Without it on_error says so.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Optional

from modules.capture import Capture

SUPPORTED_PROTOCOLS = ("ARP", "DNS")

_MAX_EVENTS_PER_SEC = 4


@dataclass
class LiveFrameEvent:
    protocol: str        # "ARP" | "DNS"
    src_ip: str
    src_mac: str
    dst_ip: str
    summary: str
    is_reply: bool
    is_broadcast: bool
    ts: float


class LiveProtocolFeed:
    """Runs a live per-protocol packet capture until :meth:`stop` is called."""

    def __init__(
        self,
        protocol: str,
        on_event: Callable[[LiveFrameEvent], None],
        on_error: Callable[[str], None],
    ):
        if protocol not in SUPPORTED_PROTOCOLS:
            raise ValueError(f"unsupported protocol for live feed: {protocol!r}")
        self.protocol = protocol
        self.on_event = on_event
        self.on_error = on_error
        self._sniffer: Optional[Capture] = None
        self.event_count = 0
        self.overflow_count = 0
        self._window_start = 0.0
        self._window_count = 0

    # ── Rate limiting ────────────────────────────────────────────────────────

    def _rate_limited(self) -> bool:
        """True if this event should be dropped (>4 already this 1s window)."""
        now = time.monotonic()
        if now - self._window_start >= 1.0:
            self._window_start = now
            self._window_count = 0
        self._window_count += 1
        if self._window_count > _MAX_EVENTS_PER_SEC:
            self.overflow_count += 1
            return True
        return False

    # ── Packet handlers ──────────────────────────────────────────────────────

    def _handle_arp(self, fact: list) -> None:
        """[1 asks or 2 answers, sender MAC, sender address, asked address, ...]"""
        op, src_mac, src_ip, asked_ip = fact[:4]
        if op not in (1, 2) or self._rate_limited():
            return
        is_broadcast = op == 1   # gratuitous / request ARPs radiate
        evt = LiveFrameEvent(
            protocol="ARP",
            src_ip=src_ip,
            src_mac=src_mac,
            dst_ip=asked_ip,
            summary=(
                f"Who has {asked_ip}? Tell {src_ip}" if is_broadcast
                else f"{src_ip} is at {src_mac}"
            ),
            is_reply=(op == 2),
            is_broadcast=is_broadcast,
            ts=time.time(),
        )
        self.event_count += 1
        self.on_event(evt)

    def _handle_dns(self, fact: list) -> None:
        """[sender, its MAC, receiver, True for an answer, the name that was asked for]"""
        src_ip, src_mac, dst_ip, is_reply, qname = fact
        if self._rate_limited():
            return
        if qname:
            summary = f"Response for {qname}" if is_reply else f"Query for {qname}"
        else:
            summary = "DNS response" if is_reply else "DNS query"
        evt = LiveFrameEvent(
            protocol="DNS",
            src_ip=src_ip,
            src_mac=src_mac,
            dst_ip=dst_ip,
            summary=summary,
            is_reply=is_reply,
            is_broadcast=False,
            ts=time.time(),
        )
        self.event_count += 1
        self.on_event(evt)

    # ── Lifecycle ────────────────────────────────────────────────────────────

    def start(self) -> None:
        handler = self._handle_arp if self.protocol == "ARP" else self._handle_dns
        self._sniffer = Capture(self.protocol.lower(), handler, on_failure=lambda why: self.on_error(
            f"Live {self.protocol} capture is not running: {why}"))
        self._sniffer.start()

    def stop(self) -> None:
        if self._sniffer:
            self._sniffer.stop()
