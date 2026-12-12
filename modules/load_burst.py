"""Short download burst for the connection watch's optional load test.

On the reference 5G line, failures were worse while the line was busy. When
the user ticks "Also test under load", the watch runs this burst part-way
through and compares the probes taken during it with the rest
(modules/layer_watch_findings.py).

Several parallel HTTPS downloads from the configured speed-test endpoint, for at
most ``duration_s`` seconds and at most ``max_bytes`` in total — the line may
be metered, so the cap is hard and stated in the UI.

Some networks throttle a test host instead of blocking it (Russia: Cloudflare and others,
about 16 KB per connection since 2025-06-09). Every stream then connects fast, receives
the same few KB and stalls until the read times out. That signature makes the result
``not_testable`` with ``THROTTLE_REASON`` — never a throughput number (regional-networks
plan 5.5a).

Pure Python — no PyQt imports.
"""
from __future__ import annotations

import logging
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, List, Optional

from modules.probe_settings import load_probe_settings

log = logging.getLogger(__name__)

__all__ = ["BurstResult", "StreamStat", "run_burst", "throttle_signature",
           "LOAD_SECONDS", "MAX_BYTES", "THROTTLE_REASON"]

LOAD_SECONDS = 15.0
MAX_BYTES = 50_000_000           # 50 MB — stated next to the checkbox
STREAMS = 4
_CHUNK = 64 * 1024
_TIMEOUT_S = 5.0

# Throttle signature: every connection's first byte within FAST_FIRST_BYTE_S, then a
# stall (read timeout) after STALL_MIN_BYTES..STALL_MAX_BYTES, all of a similar size.
FAST_FIRST_BYTE_S = 1.0
STALL_MIN_BYTES = 4 * 1024
STALL_MAX_BYTES = 64 * 1024
STALL_SIZE_RATIO = 2.0
THROTTLE_REASON = ("This test server is limited on your network, so this test can't "
                   "measure your line. Choose another download address in Probe Targets.")


@dataclass
class StreamStat:
    """One download connection: time to its first byte, bytes, and whether it stalled."""
    first_byte_s: Optional[float] = None
    bytes: int = 0
    stalled: bool = False


@dataclass
class BurstResult:
    start_ts: float
    seconds: float = 0.0
    bytes: int = 0
    mbps: float = 0.0
    error: str = ""
    capped: bool = False
    streams: List[StreamStat] = field(default_factory=list)
    not_testable: bool = False
    not_testable_reason: str = ""


def _is_timeout(exc: BaseException) -> bool:
    """A read that timed out — directly, or wrapped by urllib (``URLError.reason``)."""
    return isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError)


def throttle_signature(streams: List[StreamStat]) -> bool:
    """True when every connection (at least two) got its first byte fast, then stalled
    after a similar small amount — a throttled host, not a slow line."""
    if len(streams) < 2:
        return False
    for s in streams:
        if not s.stalled or s.first_byte_s is None or s.first_byte_s > FAST_FIRST_BYTE_S:
            return False
        if not STALL_MIN_BYTES <= s.bytes <= STALL_MAX_BYTES:
            return False
    sizes = [s.bytes for s in streams]
    return max(sizes) <= STALL_SIZE_RATIO * min(sizes)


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
    url: Optional[str] = None,
) -> BurstResult:
    """Download for ``duration_s`` seconds or ``max_bytes``, whichever comes first."""
    res = BurstResult(start_ts=time.time())
    url = load_probe_settings().load_url if url is None else url
    if not url:
        res.error = "Load test disabled in Probe Targets"
        return res
    download_url = url
    lock = threading.Lock()
    errors: List[str] = []
    t0 = clock()
    deadline = t0 + duration_s

    def _done() -> bool:
        return (clock() >= deadline or res.bytes >= max_bytes
                or (stop_event is not None and stop_event.is_set()))

    def _stream() -> None:
        while not _done():
            stat = StreamStat()
            opened = clock()
            try:
                with open_url(download_url, _TIMEOUT_S) as resp:
                    while not _done():
                        chunk = resp.read(_CHUNK)
                        if not chunk:
                            break
                        if stat.first_byte_s is None:
                            stat.first_byte_s = clock() - opened
                        stat.bytes += len(chunk)
                        with lock:
                            res.bytes += min(len(chunk), max_bytes - res.bytes)
            except Exception as exc:
                # A failed stream is part of the answer (the line is struggling).
                log.debug("load_burst: stream failed", exc_info=True)
                errors.append(type(exc).__name__)
                stat.stalled = stat.bytes > 0 and _is_timeout(exc)
                with lock:
                    res.streams.append(stat)
                return
            with lock:
                res.streams.append(stat)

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
    if throttle_signature(res.streams):
        res.not_testable = True
        res.not_testable_reason = THROTTLE_REASON
    return res
