"""Modem readings next to each connection-watch drop.

The modem plugin logs a reading to ``modem_signal_log`` every few minutes
(every carrier since schema v24: the 4G primary carrier, each secondary
carrier and the 5G carrier). For each drop the connection watch caught, the
nearest stored reading is shown with how long before or after the drop it was
taken — the evidence that ties a drop to the radio (or rules it out).

Stale readings. Calibrated on 1,083 stored polls from the reference ZTE MC889
(Oct–Nov 2026): at a fixed location integer RSRP/RSRQ legitimately stay put
for an hour or more, while SNR/SINR never repeated more than 5 polls running.
So:
  * a whole reading identical for ``FROZEN_POLLS`` polls — SINR included — is
    flagged as the modem possibly not updating;
  * a single value unchanged for ``STALE_FIELD_POLLS`` polls while others move
    is marked "unchanged ×N", stated as a fact rather than called broken.

Pure Python — no PyQt imports.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from modules.zte_client import carriers_from_json

__all__ = ["DropReading", "nearest", "stale_fields", "frozen_polls", "summarize",
           "drop_readings", "format_drop_reading"]

MAX_GAP_S = 300.0           # a reading further than this from a drop says nothing about it
STALE_FIELD_POLLS = 10      # ~30 min at the 3-minute poll interval
FROZEN_POLLS = 4

_TRACKED = ("lte_rsrp", "lte_snr", "lte_rsrq", "nr5g_rsrp", "nr5g_sinr", "nr5g_rsrq")


@dataclass
class DropReading:
    episode_ts: float
    layer: str
    point: object             # ModemSignalPoint
    offset_s: float           # reading ts − drop ts (negative = before the drop)
    text: str


def nearest(points: Sequence, ts: float, max_gap_s: float = MAX_GAP_S) -> Optional[Tuple[object, float]]:
    best = None
    for p in points:
        off = p.ts - ts
        if abs(off) <= max_gap_s and (best is None or abs(off) < abs(best[1])):
            best = (p, off)
    return best


def _run_back(ordered: List, idx: int, same) -> int:
    run = 1
    for j in range(idx - 1, -1, -1):
        if not same(ordered[j], ordered[idx]):
            break
        run += 1
    return run


def frozen_polls(points: Sequence, point) -> int:
    """Polls in a row (ending at ``point``) with every tracked value identical; 0 if fewer
    than FROZEN_POLLS or nothing tracked."""
    ordered = sorted(points, key=lambda p: p.ts)
    idx = ordered.index(point)
    if all(getattr(point, f, None) is None for f in _TRACKED):
        return 0
    run = _run_back(ordered, idx, lambda a, b: all(getattr(a, f, None) == getattr(b, f, None)
                                                   for f in _TRACKED))
    return run if run >= FROZEN_POLLS else 0


def stale_fields(points: Sequence, point) -> Dict[str, int]:
    """{field: polls unchanged} for values stuck while the rest of the reading moved."""
    ordered = sorted(points, key=lambda p: p.ts)
    idx = ordered.index(point)
    out: Dict[str, int] = {}
    for f in _TRACKED:
        if getattr(point, f, None) is None:
            continue
        run = _run_back(ordered, idx, lambda a, b, f=f: getattr(a, f, None) == getattr(b, f, None))
        if run < STALE_FIELD_POLLS:
            continue
        window = ordered[idx - run + 1: idx + 1]
        others_moved = any(len({getattr(p, g, None) for p in window}) > 1
                           for g in _TRACKED if g != f)
        if others_moved:
            out[f] = run
    return out


def _band(raw: Optional[str]) -> str:
    m = re.search(r"(\d+)\s*$", raw or "")
    return f"B{m.group(1)}" if m else (raw or "?")


def _num(v, fmt: str) -> Optional[str]:
    return None if v is None else format(float(v), fmt)


def _part(label: str, rsrp, sinr, rssi=None, stale: Optional[Dict[str, int]] = None,
          rsrp_key: str = "", sinr_key: str = "") -> str:
    stale = stale or {}
    bits = [label]
    if rsrp is not None:
        bits.append(f"RSRP {_num(rsrp, '.0f')}"
                    + (f" (unchanged ×{stale[rsrp_key]})" if rsrp_key in stale else ""))
    if sinr is not None:
        bits.append(f"SINR {_num(sinr, '.1f')}"
                    + (f" (unchanged ×{stale[sinr_key]})" if sinr_key in stale else ""))
    if rssi is not None:
        bits.append(f"RSSI {_num(rssi, '.0f')}")
    return " ".join(bits)


def summarize(point, stale: Optional[Dict[str, int]] = None, frozen: int = 0) -> str:
    """One line per reading: every carrier's RSRP/SINR, primary RSSI, stale marks."""
    parts: List[str] = []
    carriers = carriers_from_json(getattr(point, "carriers", None))
    pcc = next((c for c in carriers if c.role == "PCC"), None)
    lte_band = pcc.band if pcc and pcc.band else _band(point.lte_band)
    if point.lte_rsrp is not None or point.lte_snr is not None:
        parts.append(_part(f"4G {lte_band}", point.lte_rsrp, point.lte_snr,
                           getattr(point, "lte_rssi", None), stale, "lte_rsrp", "lte_snr"))
    for c in carriers:
        if c.role.startswith("SCC"):
            parts.append(_part(f"+{c.band or '?'}", c.rsrp, c.sinr))
    if point.nr5g_rsrp is not None or point.nr5g_sinr is not None:
        parts.append(_part(f"5G {point.nr5g_band or 'NR'}", point.nr5g_rsrp, point.nr5g_sinr,
                           None, stale, "nr5g_rsrp", "nr5g_sinr"))
    text = " · ".join(parts) if parts else "no signal values"
    if frozen:
        text += f" — identical for {frozen} polls, the modem may not be updating"
    return text


def drop_readings(res) -> List[DropReading]:
    """The nearest modem reading for each drop in a WatchResult (``res.modem_samples``)."""
    points = list(getattr(res, "modem_samples", None) or [])
    out: List[DropReading] = []
    if not points:
        return out
    for e in res.episodes:
        hit = nearest(points, e.start_ts)
        if hit is None:
            continue
        p, off = hit
        out.append(DropReading(e.start_ts, e.layer, p, off,
                               summarize(p, stale_fields(points, p), frozen_polls(points, p))))
    return out


def format_drop_reading(d: DropReading) -> str:
    secs = int(round(abs(d.offset_s)))
    when = "at the drop" if secs == 0 else f"{secs} s {'before' if d.offset_s < 0 else 'after'}"
    return f"{d.text} (reading {when})"
