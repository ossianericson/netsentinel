"""modules/review_prompt.py — when the app may ask for a review."""
from __future__ import annotations

import datetime as dt

import pytest

from modules.review_prompt import (
    MAX_TIMES_SHOWN, MIN_DAYS_BETWEEN, MIN_DAYS_USED, ReviewState,
    record_done, record_shown, record_use_day, should_ask,
)

_DAY = 86400.0
_NOW = 1_800_000_000.0
_READY = ReviewState(days_used=MIN_DAYS_USED)


def test_each_calendar_day_counts_once():
    state = ReviewState()
    day = dt.date(2026, 12, 1)
    for _ in range(5):
        state = record_use_day(state, day)
    assert state.days_used == 1
    assert record_use_day(state, day + dt.timedelta(days=9)).days_used == 2


def test_not_asked_before_enough_days_of_use():
    assert not should_ask(ReviewState(days_used=MIN_DAYS_USED - 1), _NOW)
    assert should_ask(_READY, _NOW)


def test_second_ask_waits_and_there_is_no_third():
    state = record_shown(_READY, _NOW)
    assert not should_ask(state, _NOW + (MIN_DAYS_BETWEEN - 1) * _DAY)
    later = _NOW + (MIN_DAYS_BETWEEN + 1) * _DAY
    assert should_ask(state, later)
    state = record_shown(state, later)
    assert state.times_shown == MAX_TIMES_SHOWN
    assert not should_ask(state, later + 1000 * _DAY)


def test_never_asked_again_after_the_review_page_was_opened():
    assert not should_ask(record_done(_READY), _NOW + 1000 * _DAY)


@pytest.mark.parametrize("category", [
    "Local Network / Router Unreachable", "External ISP Issue", "DNS Resolution Failure",
])
def test_not_asked_while_the_network_is_down(category):
    assert not should_ask(_READY, _NOW, categories=["High Jitter — Unstable Latency", category])


def test_not_asked_when_the_user_reported_no_connection():
    assert not should_ask(_READY, _NOW, symptom="noconn")
    assert should_ask(_READY, _NOW, symptom="slow", categories=["Very Low Download Speed"])


def test_offline_categories_are_ones_the_correlator_emits():
    """A renamed category would silently disable the offline check."""
    from pathlib import Path
    from modules.review_prompt import _OFFLINE_CATEGORIES
    src = (Path(__file__).parents[1] / "modules" / "root_cause_correlator.py").read_text(encoding="utf-8")
    for category in _OFFLINE_CATEGORIES:
        assert f'category="{category}"' in src


def test_state_survives_a_round_trip():
    state = record_shown(record_use_day(_READY, dt.date(2026, 12, 1)), _NOW)
    assert ReviewState.from_json(state.to_json()) == state


@pytest.mark.parametrize("raw", [None, "", "nope", "[]", "3", '{"days_used": "x"}',
                                 '{"last_shown_ts": null}'])
def test_damaged_state_reads_as_fresh(raw):
    assert ReviewState.from_json(raw) == ReviewState()
