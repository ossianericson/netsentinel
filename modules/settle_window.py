"""Settle window — "I just changed a setting", as a Maintenance Window.

After a router, modem or DNS change the network takes 10–15 minutes to settle
(DHCP renewals, mesh re-election, the modem re-attaching to the cell), and a
What's Wrong? run in that time mostly measures the change, not the fault.
Marking the change creates an ordinary MaintenanceWindow for all hosts —
alerts are suppressed and it is listed on the Maintenance Windows page like
any other — and What's Wrong? greys out results taken inside it.

Pure Python — no PyQt imports.
"""
from __future__ import annotations

import time
from typing import Iterable, Optional

from modules.maintenance_window import MaintenanceWindow

__all__ = ["SETTLE_MINUTES", "SETTLE_LABEL", "make_settle_window", "settle_window_for"]

SETTLE_MINUTES = 15
SETTLE_LABEL = "Settling after a change"


def make_settle_window(note: str = "", now: Optional[float] = None,
                       minutes: int = SETTLE_MINUTES) -> MaintenanceWindow:
    start = int(now if now is not None else time.time())
    label = f"{SETTLE_LABEL}: {note.strip()}" if note.strip() else SETTLE_LABEL
    return MaintenanceWindow(label=label, start_ts=start, end_ts=start + minutes * 60, hosts=[])


def _is_settle(w: MaintenanceWindow) -> bool:
    return w.active and w.label.startswith(SETTLE_LABEL) and w.daily_start_hour is None


def settle_window_for(windows: Iterable[MaintenanceWindow], start_ts: float,
                      end_ts: Optional[float] = None) -> Optional[MaintenanceWindow]:
    """The settle window overlapping [start_ts, end_ts], latest-ending first; None if none."""
    end = start_ts if end_ts is None else end_ts
    hits = [w for w in windows if _is_settle(w) and w.start_ts <= end and start_ts <= w.end_ts]
    return max(hits, key=lambda w: w.end_ts) if hits else None
