"""Short download burst for the connection watch's optional load test.

On the reference 5G line, failures were worse while the line was busy. When
the user ticks "Also test under load", the watch runs this burst part-way
through and compares the probes taken during it with the rest
(modules/layer_watch_findings.py).

Several parallel HTTPS downloads from Cloudflare's speed-test endpoint, for at
most ``duration_s`` seconds and at most ``max_bytes`` in total — the line may
be metered, so the cap is hard and stated in the UI.

Pure Python — no PyQt imports.
"""
from __future__ import annotations

import logging
import threading
import time
import urllib.request
from dataclasses import dataclass
from typing import Callable, List, Optional

log = logging.getLogger(__name__)

__all__ = ["BurstResult", "run_burst", "LOAD_SECONDS", "MAX_BYTES"]

LOAD_SECONDS = 15.0
MAX_BYTES = 50_000_000           # 50 MB — stated next to the checkbox
STREAMS = 4
_CHUNK = 64 * 1024
_URL = "https://speed.cloudflare.com/__down?bytes=25000000"
_TIMEOUT_S = 5.0


@dataclass
class BurstResult:
    start_ts: float
    seconds: float = 0.0
    bytes: int = 0
    mbps: float = 0.0
    error: str = ""
    capped: bool = False


def _open(url: str, timeout: float):
    req = urllib.request.Request(url, headers={"User-Agent": "NetSentinel"})
    return urllib.request.urlopen(req, timeout=timeout)  # noqa: S310 — fixed https URL


def run_burst(
    duration_s: float = LOAD_SECONDS,
    *,
    streams: int = STREAMS,
    max_bytes: int = MAX_BYTES,
    stop_event: Optional[threading.Event] = None,
    open_url: Callable = _open,
    clock: Callable[[], float] = time.monotonic,
    url: str = _URL,
) -> BurstResult:
    """Download for ``duration_s`` seconds or ``max_bytes``, whichever comes first."""
    res = BurstResult(start_ts=time.time())
    lock = threading.Lock()
    errors: List[str] = []
    t0 = clock()
    deadline = t0 + duration_s

    def _done() -> bool:
        return (clock() >= deadline or res.bytes >= max_bytes
                or (stop_event is not None and stop_event.is_set()))

    def _stream() -> None:
        while not _done():
            try:
                with open_url(url, _TIMEOUT_S) as resp:
                    while not _done():
                        chunk = resp.read(_CHUNK)
                        if not chunk:
                            break
                        with lock:
                            res.bytes += len(chunk)
            except Exception as exc:
                # A failed stream is part of the answer (the line is struggling).
                log.debug("load_burst: stream failed", exc_info=True)
                errors.append(type(exc).__name__)
                return

    if streams <= 1:
        _stream()
    else:
        threads = [threading.Thread(target=_stream, name=f"LoadBurst{i}", daemon=True)
                   for i in range(streams)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(duration_s + _TIMEOUT_S + 1)
    res.seconds = max(clock() - t0, 1e-6)
    res.capped = res.bytes >= max_bytes
    res.mbps = res.bytes * 8 / 1e6 / res.seconds
    if not res.bytes and errors:
        res.error = errors[0]
    return res
