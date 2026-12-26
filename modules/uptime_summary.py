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

__all__ = ["devices_checked", "average_uptime", "internet_uptime", "uptime_over", "history_missing", "span_words",
           "row_name", "sleeps", "DAY", "WEEK", "MONTH"]

DAY, WEEK, MONTH = 24.0, 168.0, 720.0    # hours; query_uptime_table() names its columns str(hours)
# How much history a column needs. The day fills from the first check on. Records are kept for 30
# days and a PC is not always on, so for the month 27 are enough.
_NEEDS = {DAY: 0.0, WEEK: WEEK, MONTH: 27 * 24.0}


def uptime_over(row: Dict, hours: float) -> Optional[float]:
    """The uptime of one row in the last `hours`. None while it has not been watched for that long:
    "100 % in 30 days" two minutes after the first start is no measurement."""
    history = row.get("history_h")
    if history is not None and history < _NEEDS.get(hours, hours):
        return None
    return row.get(str(hours))


def history_missing(row: Dict, hours: float) -> str:
    """Why uptime_over() has no answer yet, "" when that is not the reason."""
    if row.get(str(hours)) is None or uptime_over(row, hours) is not None:
        return ""
    return (f"Shown once there are {hours / 24:.0f} days of history. "
            f"So far: {span_words(row['history_h'])}.")


def span_words(hours: float, exact: bool = False) -> str:
    """"2 minutes", "9 hours", "8 days"; with `exact` also "1 day 9 hours"."""
    def count(n: int, unit: str) -> str:
        return f"{n} {unit}{'' if n == 1 else 's'}"

    if hours < 1:
        return count(max(1, int(hours * 60)), "minute")
    if hours < 24:
        return count(int(hours), "hour")
    rest = int(hours % 24)
    return count(int(hours // 24), "day") + (f" {count(rest, 'hour')}" if exact and rest else "")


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
