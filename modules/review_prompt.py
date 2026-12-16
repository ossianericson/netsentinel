"""When the app may ask for a review.

Pure rules, no Qt and no I/O: `ui/widgets/review_card.py` owns the stored state and
the card, which appears under a finished What's Wrong? result. The state stays on
this PC; nothing here reports whether a review was written, because the app cannot
know — `done` means the review page was opened.
"""
from __future__ import annotations

import datetime as _dt
import json
from dataclasses import asdict, dataclass, replace
from typing import Iterable, Optional

MIN_DAYS_USED = 3       # separate calendar days the app was started on
MAX_TIMES_SHOWN = 2     # in total, ever
MIN_DAYS_BETWEEN = 30   # between the first and the second ask

# Findings that mean the review page could not load (root_cause_correlator categories).
_OFFLINE_CATEGORIES = frozenset({
    "Local Network / Router Unreachable",
    "External ISP Issue",
    "DNS Resolution Failure",
})


@dataclass(frozen=True)
class ReviewState:
    days_used: int = 0
    last_day: str = ""           # ISO date of the last counted day
    times_shown: int = 0
    last_shown_ts: float = 0.0
    done: bool = False           # the review page was opened

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, raw: Optional[str]) -> "ReviewState":
        """Stored state, or a fresh one when it is missing or damaged."""
        try:
            data = json.loads(raw or "{}")
            return cls(
                days_used=int(data.get("days_used", 0)),
                last_day=str(data.get("last_day", "")),
                times_shown=int(data.get("times_shown", 0)),
                last_shown_ts=float(data.get("last_shown_ts", 0.0)),
                done=bool(data.get("done", False)),
            )
        except (AttributeError, TypeError, ValueError):
            return cls()


def record_use_day(state: ReviewState, today: _dt.date) -> ReviewState:
    """Count *today* once, however often the app is started."""
    day = today.isoformat()
    if state.last_day == day:
        return state
    return replace(state, days_used=state.days_used + 1, last_day=day)


def record_shown(state: ReviewState, now_ts: float) -> ReviewState:
    return replace(state, times_shown=state.times_shown + 1, last_shown_ts=now_ts)


def record_done(state: ReviewState) -> ReviewState:
    return replace(state, done=True)


def should_ask(state: ReviewState, now_ts: float, *, symptom: str = "",
               categories: Iterable[str] = ()) -> bool:
    """Whether to ask under a diagnosis of *symptom* that found *categories*."""
    if state.done or state.days_used < MIN_DAYS_USED or state.times_shown >= MAX_TIMES_SHOWN:
        return False
    if symptom == "noconn" or not _OFFLINE_CATEGORIES.isdisjoint(categories):
        return False
    return state.times_shown == 0 or now_ts - state.last_shown_ts >= MIN_DAYS_BETWEEN * 86400
