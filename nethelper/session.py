"""
One conversation with the helper: a JSON object per line, in both directions (protocol 1).

    helper   {"helper":"NetSentinel","protocol":1,"ops":[...],"interfaces":["eth0"],"listens":true}
    window   {"id":7,"op":"listen","args":{"what":"arp","seconds":20}}
    helper   {"id":7,"ev":"data","facts":[...],"missed":0,"seconds":0.0}
    helper   {"id":7,"ev":"done","result":{"frames":812}}
    window   {"id":7,"op":"cancel"}

An error is {"id":7,"ev":"error","code":...,"detail":...}: bad_request, not_allowed, no_permission, network,
busy or internal. The detail is for a log and never for the screen; the window has its own words (RULE-A2).
When the window goes away, every job ends.
"""
from __future__ import annotations

import json
import os
import select
import threading
import time
from typing import Any, Dict, List, Optional

from nethelper import PROTOCOL, link_linux, ops
from nethelper.adapter import CaptureError

LONGEST_LINE = 16384
MOST_JOBS = 40
_DHCP_EVERY_S = 5.0
_LOOK_MS = 300              # how soon a caller that no longer reads is noticed

_last_dhcp = [0.0]          # for all conversations together
_dhcp_lock = threading.Lock()


class _Busy(Exception):
    pass


class Session:
    def __init__(self, from_caller: int, to_caller: int) -> None:
        self._in, self._out = from_caller, to_caller
        self._writing = threading.Lock()
        self._gone = threading.Event()
        self._jobs: Dict[int, threading.Event] = {}

    def _say(self, **message: Any) -> None:
        data = memoryview((json.dumps(message, separators=(",", ":")) + "\n").encode("utf-8"))
        with self._writing:
            try:
                while data and not self._gone.is_set():
                    data = data[os.write(self._out, data):]
            except OSError:
                self._gone.set()         # the caller does not read any more
                self._stop_all()

    def _error(self, number: Optional[int], code: str, detail: str = "") -> None:
        self._say(id=number, ev="error", code=code, detail=detail[:300])

    def _stop_all(self) -> None:
        for stop in list(self._jobs.values()):
            stop.set()

    def run(self) -> None:
        """Until the caller hangs up."""
        try:
            interfaces = [adapter.name for adapter in ops.link.adapters()]
        except (CaptureError, OSError):
            interfaces = []              # each question then says what is wrong
        self._say(helper="NetSentinel", protocol=PROTOCOL, ops=sorted(ops.HELPER_OPS), interfaces=interfaces,
                  listens=link_linux.allowed())
        ready = select.poll()                                       # type: ignore[attr-defined,unused-ignore]
        ready.register(self._in, select.POLLIN)                     # type: ignore[attr-defined,unused-ignore]
        waiting = b""
        try:
            while not self._gone.is_set():
                if not ready.poll(_LOOK_MS):
                    continue
                try:
                    new = os.read(self._in, 65536)
                except OSError:
                    break
                if not new:
                    break
                *lines, waiting = (waiting + new).split(b"\n")
                if max(map(len, [*lines, waiting])) > LONGEST_LINE:
                    self._error(None, "bad_request", "the line is too long")
                    break
                for line in lines:
                    self._read(line)
        finally:
            self._gone.set()
            self._stop_all()

    def _read(self, line: bytes) -> None:
        number: Optional[int] = None
        try:
            asked = json.loads(line)
            if not isinstance(asked, dict):
                raise ops.Refused("one JSON object per line")
            given, op, args = asked.get("id"), asked.get("op"), asked.get("args", {})
            if type(given) is not int or not 0 < given < 1 << 31:
                raise ops.Refused("id: a whole number from 1")
            number = given
            if op == "cancel":
                if number in self._jobs:
                    self._jobs[number].set()
                return
            if op not in ops.HELPER_OPS or not isinstance(args, dict):
                raise ops.Refused("op: not known" if isinstance(args, dict) else "args: an object")
            if number in self._jobs:
                raise ops.Refused("id: in use")
            if len(self._jobs) >= MOST_JOBS:
                raise _Busy("too many questions at a time")
            job = ops.prepare(op, args)
            if op == "dhcp_discover":
                self._take_turn()
        except _Busy as exc:
            self._error(number, "busy", str(exc))
        except ops.Refused as exc:
            self._error(number, "bad_request", str(exc))
        except (ValueError, TypeError, RecursionError):
            self._error(number, "bad_request", "not JSON")
        except (CaptureError, OSError) as exc:
            self._error(number, getattr(exc, "code", "network"), str(exc))
        else:
            stop = self._jobs[number] = threading.Event()
            threading.Thread(target=self._work, args=(number, job, stop), daemon=True).start()

    @staticmethod
    def _take_turn() -> None:
        """Every DHCP server on the network answers that question, so it is not asked all the time."""
        with _dhcp_lock:
            now = time.monotonic()
            if _last_dhcp[0] and now - _last_dhcp[0] < _DHCP_EVERY_S:
                raise _Busy("asked a moment ago")
            _last_dhcp[0] = now

    def _work(self, number: int, job: ops.Job, stop: threading.Event) -> None:
        def report(facts: List[list], missed: int = 0, seconds: float = 0.0) -> None:
            self._say(id=number, ev="data", facts=facts, missed=missed, seconds=seconds)
        try:
            result = job(stop, report)
        except CaptureError as exc:
            self._jobs.pop(number, None)
            self._error(number, exc.code, str(exc))
        except Exception as exc:
            self._jobs.pop(number, None)
            self._error(number, "internal", type(exc).__name__)
        else:
            self._jobs.pop(number, None)
            self._say(id=number, ev="done", result=result)
