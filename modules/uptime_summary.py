"""
uptime_summary.py — "how many devices are watched, and how much were they up?" One answer.

The Uptime page, Availability History, the status report, the weekly mail and Home each averaged
whatever rows they had, so one home had 19, 15 and 21 devices on the same day: internet test
addresses and guests who left weeks ago were among them.

Works on the rows of MetricStore.query_uptime_table(). Pure Python — no PyQt imports.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from modules.internet_state import is_internet_host

__all__ = ["devices_checked", "average_uptime", "internet_uptime", "row_name", "sleeps", "DAY", "WEEK"]

DAY, WEEK = 24.0, 168.0      # hours; query_uptime_table() names its columns str(hours)


def devices_checked(rows: List[Dict], hours: float = DAY) -> List[Dict]:
    """The devices in the home that were checked in the last `hours`."""
    return [r for r in rows
            if r.get(str(hours)) is not None and not is_internet_host(r.get("ip") or "")]


def average_uptime(rows: List[Dict], hours: float = DAY) -> Optional[float]:
    """Their average uptime in percent, or None when none was checked."""
    known = [r[str(hours)] for r in devices_checked(rows, hours)]
    return sum(known) / len(known) if known else None


def internet_uptime(rows: List[Dict], hours: float = DAY) -> Optional[float]:
    """How much of the time the internet answered: one answer proves that it works, so the best
    of the addresses that are checked counts. None when none was checked."""
    return max((r[str(hours)] for r in rows
                if r.get(str(hours)) is not None and is_internet_host(r.get("ip") or "")), default=None)


def row_name(row: Dict) -> str:
    """The name beside an address in a table of uptimes."""
    return row.get("hostname") or (
        "Internet (test address)" if is_internet_host(row.get("ip") or "") else "—")


def sleeps(store, ip: str) -> bool:
    """A phone, tablet or watch. It skips checks while it sleeps, so its share says nothing
    about a fault and gets no verdict."""
    handheld = getattr(store, "is_device_handheld", None)
    return callable(handheld) and handheld(ip) is True
