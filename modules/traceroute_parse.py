"""
modules/traceroute_parse.py — one parser for `tracert` and `traceroute` output.

Every hop becomes a row, including the ones that did not answer: a silent hop is the
evidence for "the fault is beyond your router" and the only source of per-hop loss.
Reads structure only (hop number, `*`, number + ms, address), never translated words
(RULE-WIN23). Used by the Health Check, Hop-by-Hop Trace and Service Diagnostics.
"""
from __future__ import annotations

import re
from typing import List, Mapping, NamedTuple, Optional, Sequence, Tuple

from modules.utils_net import RTT_UNIT

_ROW = re.compile(r"^\s*(\d{1,2})\s+(\S.*)$")
_RTT = re.compile(r"<?\s*(\d+(?:\.\d+)?|\d+,\d{1,2})\s*" + RTT_UNIT + r"(?!\w)")
_ADDRESS = re.compile(
    r"(?<![\w.:])(\d{1,3}(?:\.\d{1,3}){3}|[0-9a-f]{0,4}(?::[0-9a-f]{0,4}){2,7})(?![\w:])", re.IGNORECASE)


class TraceRow(NamedTuple):
    hop: int
    ip: str                     # "*" when nothing answered
    rtts: Tuple[float, ...]     # one per answered probe
    lost: int                   # probes without an answer

    @property
    def rtt_ms(self) -> float:
        """First answered probe, -1 when none was. "<1 ms" reads as 1."""
        return self.rtts[0] if self.rtts else -1.0


def parse_trace_rows(output: str) -> List[TraceRow]:
    """All hop rows of a trace, in order."""
    rows: List[TraceRow] = []
    for line in output.splitlines():
        m = _ROW.match(line)
        if not m:
            continue
        rest = m.group(2)
        rtts = tuple(float(r.replace(",", ".")) for r in _RTT.findall(rest))
        rest = _RTT.sub(" ", rest)
        lost = rest.split().count("*")
        address = _ADDRESS.search(rest)
        if address or lost:
            rows.append(TraceRow(int(m.group(1)), address.group(1) if address else "*", rtts, lost))
    return rows


def trace_destination(output: str) -> str:
    """The address being traced, from the header line; "" when there is none."""
    for line in output.splitlines():
        if _ROW.match(line):
            break
        found = _ADDRESS.findall(line)
        if found:
            return found[-1]        # "to www.x.com [1.2.3.4]", "to 1.1.1.1 (1.1.1.1)"
    return ""


class HopLoss(NamedTuple):
    hop: int
    ip: str
    sent: int
    loss_pct: float
    avg_rtt: float              # -1 when it never answered
    last_rtt: float
    passes_through: bool        # drops probes itself, but traffic gets past it


def hop_loss_rows(stats: Mapping[int, Mapping]) -> List[HopLoss]:
    """Per-hop loss from repeated traces ({hop: ip, sent, lost, total, last}), in order.

    Loss counts from the first hop where it lasts to the end. A hop that drops probes while
    the ones after it lose nothing only gives them low priority, and a silent hop with
    answers after it is only silent (``passes_through``).
    """
    rows: List[HopLoss] = []
    worst_ahead: Optional[float] = None
    for hop in sorted(stats, reverse=True):
        s = stats[hop]
        sent, lost = s["sent"], s["lost"]
        loss = lost / sent if sent else 0.0
        rows.append(HopLoss(hop, s["ip"], sent, loss * 100,
                            s["total"] / (sent - lost) if sent > lost else -1.0,
                            s.get("last", -1.0),
                            worst_ahead is not None and bool(loss)
                            and (worst_ahead == 0 or worst_ahead < loss == 1)))
        worst_ahead = loss if worst_ahead is None else min(worst_ahead, loss)
    return rows[::-1]


def lasting_loss_start(rows: Sequence[HopLoss]) -> Optional[HopLoss]:
    """The hop where loss that lasts to the end begins; None when the last hop loses nothing.
    A silent hop on the way is skipped: it shows nothing about loss."""
    start: Optional[HopLoss] = None
    for row in reversed(rows):
        if not row.loss_pct:
            break
        if row.loss_pct < 100 or start is None or start.loss_pct >= 100:
            start = row
    return start
