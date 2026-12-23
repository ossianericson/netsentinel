"""How many times longer a function takes on the larger of two inputs.

Other work on the machine only ever adds time. So one timing is a batch of calls (a single call
of some microseconds is mostly noise), both batches last about as long (a longer one is
interrupted more often), they run in turns (a slow moment hits both), and the best round counts.
The median of five single calls read 17x for ten times the input on a busy Windows runner, for
code that takes 9x (run 51292070498).
"""
from __future__ import annotations

import time

_BATCH_S = 0.001
_ROUNDS = 40


def _batch(fn, calls: int) -> float:
    start = time.perf_counter()
    for _ in range(calls):
        fn()
    return time.perf_counter() - start


def growth(small, large) -> float:
    """Time of one ``large()`` divided by the time of one ``small()``."""
    calls = {small: 1, large: 1}
    for fn in calls:
        while _batch(fn, calls[fn]) < _BATCH_S:
            calls[fn] *= 2
    best = dict.fromkeys(calls, float("inf"))
    for _ in range(_ROUNDS):
        for fn, n in calls.items():
            best[fn] = min(best[fn], _batch(fn, n) / n)
    return best[large] / best[small]
