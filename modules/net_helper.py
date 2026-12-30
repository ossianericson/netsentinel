"""
The Linux helper, seen from the window: is it there, what does it need, and questions to it.

Only the helper (nethelper/) may listen to the network, so that the window never runs as root
(docs/spikes/linux-network-helper.md). It is reached in one of two ways:

  - a socket that the .deb or the snap has set up; systemd or snapd starts the helper behind it
  - a child of pkexec (AppImage, from source), after an administrator's password. Only connect() opens
    that window, and connect() is for a click (RULE-UX8)

Linux only, for an ordinary account, and only when switched on: QSettings "experimental/net_helper", which
app.py hands over (on in the packages, off from source), or NETSENTINEL_NET_HELPER=1.
"""
from __future__ import annotations

import itertools
import json
import logging
import os
import queue
import select
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from modules.app_paths import appimage, snap
from nethelper import PROTOCOL
from nethelper.adapter import CaptureError

_log = logging.getLogger(__name__)

# What state() says. Each but READY names the one thing that has to be done first.
READY = "ready"
ASK_PASSWORD = "ask_password"        # connect() opens the desktop's password window
CONNECT_SNAP = "connect_snap"        # sudo snap connect netsentinel:network-control
JOIN_GROUP = "join_group"            # this account may not use the helper
OUTDATED = "outdated"                # the helper was updated while the window was open
STARTING = "starting"                # it was called and has not said a word yet: a slow PC, just after login
MISSING = "missing"                  # no helper and no pkexec, or the helper has no right itself

_SYSTEM_SOCKET = "/run/netsentinel/net.sock"
_HELLO_S = 1.5                       # state() may be asked on the GUI thread
_START_S = 30.0                      # for systemd to start it on a slow PC; only a thread of its own waits so long
_LOOK_AGAIN_S = 3.0
_MOST_WAITING = 1000                 # answers a slow page may let wait; then they count as missed
_SHORT_QUESTIONS = threading.Semaphore(24)     # the helper takes 40 at a time: the rest is for listeners

_switched_on = False
_lock = threading.RLock()
_talk: "Optional[_Talk]" = None
_waiting_for_password: Optional[subprocess.Popen] = None
_last = ("", 0.0)                    # what stood in the way, and when that was looked up
_starting: Optional[threading.Event] = None    # while a thread waits for a helper that is slow to start
_listeners: List[Callable[[str], None]] = []


def set_enabled(on: bool) -> None:
    global _switched_on
    _switched_on = on


def _ordinary_account() -> bool:
    return sys.platform.startswith("linux") and os.geteuid() != 0      # type: ignore[attr-defined,unused-ignore]


def in_use() -> bool:
    """True where questions go to the helper and not to the network adapter itself."""
    wanted = os.environ.get("NETSENTINEL_NET_HELPER", "1" if _switched_on else "0") == "1"
    return wanted and _ordinary_account()


def on_change(tell: Callable[[str], None]) -> None:
    """tell(state) after each change, on any thread: Qt code may only emit a signal there (RULE-WIN27)."""
    _listeners.append(tell)


def _tell(state_now: str) -> None:
    for tell in list(_listeners):
        try:
            tell(state_now)
        except Exception:
            _log.debug("a listener for the helper's state failed", exc_info=True)


# ── One conversation ──────────────────────────────────────────────────────────

class _NotAvailable(Exception):
    """args[0]: one of the states."""


class _Talk:
    """JSON lines to the helper and back. ask() may be called from many threads at once."""

    def __init__(self, other: "socket.socket | subprocess.Popen", hello_s: Optional[float]) -> None:
        """other: a connected socket, or the child whose stdin and stdout it talks over."""
        self.other = other
        if isinstance(other, socket.socket):
            self._reads = self._writes = other.fileno()
        else:
            assert other.stdin and other.stdout
            self._reads, self._writes = other.stdout.fileno(), other.stdin.fileno()
        self._rest = b""
        self._numbers = itertools.count(1)
        self._inboxes: Dict[int, queue.Queue] = {}
        self._sending = threading.Lock()
        self.gone = threading.Event()
        self._greet(hello_s)
        threading.Thread(target=self._read, name="net-helper", daemon=True).start()

    def _greet(self, hello_s: Optional[float]) -> None:
        in_snap, ready = snap() is not None, True
        try:
            ready = hello_s is None or bool(select.select([self._reads], [], [], hello_s)[0])
            hello = json.loads((self._lines() if ready else [b"{}"])[0])
        except (OSError, ValueError, IndexError):
            hello = {}
        if not hello and not ready:
            raise _NotAvailable(STARTING)
        if hello.get("ev") == "error":
            _log.info("the helper refused: %s", hello.get("code"))
            raise _NotAvailable(JOIN_GROUP if hello.get("code") == "not_allowed" else
                                CONNECT_SNAP if in_snap else MISSING)
        if "protocol" not in hello:
            raise _NotAvailable(MISSING)
        if hello["protocol"] != PROTOCOL:
            raise _NotAvailable(OUTDATED)
        if not hello.get("listens"):
            raise _NotAvailable(CONNECT_SNAP if in_snap else MISSING)
        _log.info("the helper answers; network adapters: %s", hello.get("interfaces"))

    def _lines(self) -> List[bytes]:
        """The next whole lines. Empty when the helper has hung up."""
        while b"\n" not in self._rest:
            new = os.read(self._reads, 1 << 16)
            if not new:
                return []
            self._rest += new
        *lines, self._rest = self._rest.split(b"\n")
        return lines

    def _read(self) -> None:
        try:
            while True:
                lines = self._lines()
                if not lines:
                    break
                for line in lines:
                    self._deliver(json.loads(line))
        except (OSError, ValueError):
            _log.debug("the conversation with the helper broke off", exc_info=True)
        self.close()
        if isinstance(self.other, socket.socket):
            self.other.close()
        elif self.other.stdout:
            self.other.stdout.close()
            self.other.wait()

    def _deliver(self, said: Dict[str, Any]) -> None:
        inbox = self._inboxes.get(said.get("id") or 0)
        if inbox is None:
            return
        if said.get("ev") == "data" and inbox.qsize() >= _MOST_WAITING:
            inbox.missed += len(said["facts"]) + said["missed"]      # type: ignore[attr-defined]
        else:
            inbox.put(said)

    def _send(self, **message: Any) -> None:
        data = memoryview((json.dumps(message, separators=(",", ":")) + "\n").encode("utf-8"))
        with self._sending:
            try:
                while data:
                    if self.gone.is_set():
                        raise CaptureError("gone", "the helper has ended")
                    data = data[os.write(self._writes, data):]
            except OSError as exc:
                raise CaptureError("gone", str(exc)) from exc

    def ask(self, op: str, args: Dict[str, Any], stop: threading.Event, report: Callable[..., None]) -> dict:
        number = next(self._numbers)
        inbox: queue.Queue = queue.Queue()
        inbox.missed = 0                                             # type: ignore[attr-defined]
        self._inboxes[number] = inbox
        try:
            self._send(id=number, op=op, args=args)
            cancelled = 0.0
            while True:
                if stop.is_set() and not cancelled:
                    cancelled = time.monotonic()
                    self._send(id=number, op="cancel")
                try:
                    said = inbox.get(timeout=0.1)
                except queue.Empty:
                    if self.gone.is_set() or cancelled and time.monotonic() - cancelled > 3:
                        raise CaptureError("gone", "the helper has ended") from None
                    continue
                missed, inbox.missed = inbox.missed, 0               # type: ignore[attr-defined]
                if said["ev"] == "data":
                    report(said["facts"], missed=said["missed"] + missed, seconds=said["seconds"])
                    continue
                if missed:
                    report([], missed=missed)
                if said["ev"] == "done":
                    return dict(said["result"])
                raise CaptureError(str(said.get("code")), str(said.get("detail") or ""))
        finally:
            self._inboxes.pop(number, None)

    def close(self) -> None:
        """Hang up. The helper ends every job then, and itself when it is a child of this program."""
        self.gone.set()
        idle = self._sending.acquire(timeout=1)      # nobody may be writing when the number is given back
        try:
            if isinstance(self.other, socket.socket):
                self.other.shutdown(socket.SHUT_RDWR)
            elif self.other.stdin:
                self.other.stdin.close()
        except OSError:
            _log.debug("the helper had hung up already", exc_info=True)
        finally:
            if idle:
                self._sending.release()


# ── The way to it ─────────────────────────────────────────────────────────────

def _socket_path() -> str:
    if snap() is not None:
        return os.path.join(os.environ.get("SNAP_COMMON", ""), "net.sock")
    return _SYSTEM_SOCKET


def _snapd_allows_it() -> bool:
    """In a snap: has the one command been typed? snapd knows. Asking the helper for that would leave a refusal in the
    system's log, every few seconds."""
    try:
        said = subprocess.run(["snapctl", "is-connected", "network-control"], capture_output=True, timeout=_HELLO_S)
    except (OSError, subprocess.SubprocessError):
        return True                                  # snapd does not say it: then the helper has to
    return said.returncode == 0 or bool(said.stderr.strip())


def _by_socket(path: str, hello_s: float) -> _Talk:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)            # type: ignore[attr-defined,unused-ignore]
    try:
        s.settimeout(hello_s)
        s.connect(path)
        s.setblocking(True)
        return _Talk(s, hello_s)
    except _NotAvailable:
        s.close()
        raise
    except OSError as exc:
        s.close()
        _log.info("the helper's socket does not answer: %s", exc)
        raise _NotAvailable(MISSING) from exc


def _command() -> List[str]:
    """What pkexec starts: the helper, never the window."""
    if getattr(sys, "frozen", False):
        image = appimage()
        if image is not None:          # root cannot look into what this account has mounted
            return [str(image), "--net-helper", "--stdio"]
        return [str(Path(sys.executable).with_name("netsentinel-net")), "--stdio"]
    helper = Path(__file__).resolve().parent.parent / "nethelper" / "__main__.py"
    # -B: root must not leave files in the source folder. -I: nor read any of this account's.
    return [sys.executable, "-B", "-I", str(helper), "--stdio"]


def _look() -> str:
    """Find out what there is, without asking anybody for anything."""
    global _talk
    in_snap, path = snap() is not None, _socket_path()
    if in_snap and not _snapd_allows_it():
        return CONNECT_SNAP
    if os.path.exists(path):
        try:
            _talk = _by_socket(path, _HELLO_S)
            return READY
        except _NotAvailable as exc:
            return str(exc.args[0])
    return ASK_PASSWORD if not in_snap and shutil.which("pkexec") else MISSING


def _wait_for_a_slow_start(path: str, over: threading.Event) -> None:
    """On a thread of its own. Calls once more and gives systemd the time to start it."""
    global _talk, _last, _starting
    talk: Optional[_Talk] = None
    try:
        talk, now = _by_socket(path, _START_S), READY
    except _NotAvailable as exc:
        now = MISSING if exc.args[0] == STARTING else str(exc.args[0])
    with _lock:
        wanted = _starting is over                   # close() ends the wait
        if wanted:
            _talk, _starting, _last = talk, None, (now, time.monotonic())
    if not wanted and talk is not None:
        talk.close()
    over.set()
    if wanted:
        _tell(now)


def state() -> str:
    """READY, or what stands in the way. While a slow helper starts, the window hears STARTING at once,
    and a check, on any other thread, gets the answer when there is one."""
    global _talk, _last, _starting
    with _lock:
        if _talk is not None and not _talk.gone.is_set():
            return READY
        before, when = _last
        now = before
        looked_a_moment_ago = _talk is None and time.monotonic() - when < _LOOK_AGAIN_S
        if _starting is None and not (before and (looked_a_moment_ago or _waiting_for_password is not None)):
            _talk = None
            now = _look()
            _last = (now, time.monotonic())
            if now == STARTING:
                _starting = threading.Event()
                threading.Thread(target=_wait_for_a_slow_start, args=(_socket_path(), _starting),
                                 name="net-helper-start", daemon=True).start()
        starting = _starting
    if now != before:
        _tell(now)
    if starting is not None and threading.current_thread() is not threading.main_thread():
        starting.wait(_START_S + _HELLO_S)
        with _lock:
            now = READY if _talk is not None and not _talk.gone.is_set() else _last[0]
    return now


def connect() -> str:
    """After a click: open the desktop's password window if that is what is missing, and wait for it.
    Not on the GUI thread. Returns the new state."""
    global _talk, _waiting_for_password, _last
    now = state()
    if now != ASK_PASSWORD:
        return now
    with _lock:
        if _waiting_for_password is not None:
            return ASK_PASSWORD                      # the window is open already
        _waiting_for_password = process = subprocess.Popen(
            ["pkexec", *_command()], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    talk: Optional[_Talk] = None
    try:
        talk = _Talk(process, None)
        now = READY
    except _NotAvailable as exc:
        # Closed, or a wrong password: it can be tried again. OUTDATED stays what it is.
        now = ASK_PASSWORD if exc.args[0] == MISSING else str(exc.args[0])
        process.communicate()                        # with an empty stdin it ends, whatever it was
    with _lock:
        _talk, _waiting_for_password = talk, None
        _last = (now, time.monotonic())
    _tell(now)
    return now


def close() -> None:
    """The window ends, and so does the helper."""
    global _talk, _last, _starting
    with _lock:
        talk, waiting = _talk, _waiting_for_password
        _talk, _last, _starting = None, ("", 0.0), None
    if talk is not None:
        talk.close()
    if waiting is not None:
        waiting.terminate()                          # the password window: pkexec is still this account's


# ── Questions ─────────────────────────────────────────────────────────────────

def ask(op: str, args: Dict[str, Any], stop: threading.Event, report: Callable[..., None]) -> dict:
    """As a job of nethelper.ops, done by the helper. Raises CaptureError."""
    short = op != "listen"
    while short and not _SHORT_QUESTIONS.acquire(timeout=0.2):
        if stop.is_set():
            return {}
    try:
        until = time.monotonic() + 15
        while True:
            now = state()
            talk = _talk
            if now != READY or talk is None:
                raise CaptureError("no_permission", f"the Linux helper is not available: {now}")
            try:
                return talk.ask(op, args, stop, report)
            except CaptureError as exc:
                # The DHCP question is taken once in a few seconds, and there is room for so many at a time.
                if exc.code != "busy" or time.monotonic() > until or stop.wait(0.3):
                    raise
    finally:
        if short:
            _SHORT_QUESTIONS.release()
