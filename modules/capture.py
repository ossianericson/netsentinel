"""
The one door to the network adapter, for every module that listens to it or sends a question.

    Capture("arp", self._handle)        listens in a thread of its own, until stop()
    ask("tcp_syn", hosts=[...], ...)    one question, and waits for the end of it

The packet code is nethelper/. On Windows and macOS, and for root on Linux, it runs in this process. For an
ordinary account on Linux the helper does it, where there is one (modules/net_helper.py). Where there is
none, questions still go out as ordinary connections and datagrams (modules/plain_probes.py). Only
listening needs the right.

A fact is a short list; nethelper/listeners.py and nethelper/probes.py say what is in it.
"""
from __future__ import annotations

import logging
import sys
import threading
import time
from typing import Any, Callable, Dict, Optional

from modules import net_helper, plain_probes, utils
from modules.utils_net import capture_failure
from nethelper import ops
from nethelper.adapter import CaptureError, my_address

_log = logging.getLogger(__name__)

_A_DAY = 86400


def missing() -> str:
    """What stands between this PC's network adapter and the app: "" (nothing), "no_driver" (Npcap or libpcap),
    "no_rights" (administrator or root), or on Linux what the helper needs (the states of net_helper)."""
    if not utils.is_npcap_available():      # never on Linux
        return "no_driver"
    if net_helper.in_use():                 # only on Linux
        state = net_helper.state()
        return "" if state == net_helper.READY else state
    return "" if utils.is_admin() else "no_rights"


def has_rights() -> bool:
    """Started as administrator or root, or on Linux with a helper that listens for the app."""
    return missing() == "" if sys.platform.startswith("linux") else utils.is_admin()


def is_this_pc(host: str) -> bool:
    """An address of this PC itself. It cannot be asked through its own network adapter."""
    try:
        return my_address(host) == host
    except CaptureError:
        return False


def _plainly(op: str, args: Dict[str, Any]) -> bool:
    """Whether ordinary sockets have to do: an ordinary Linux account, or this PC asks itself."""
    if op not in plain_probes.OPS:
        return False
    hosts = args.get("hosts", [args["host"]] if "host" in args else [])
    linux = sys.platform.startswith("linux")
    if hosts and all(h.startswith("127.") if linux else is_this_pc(h) for h in hosts):
        return True
    return linux and (op == "udp_probe" or bool(missing()))


def _put(op: str, args: Dict[str, Any], stop: threading.Event, report: Callable[..., None]) -> dict:
    if _plainly(op, args):
        return plain_probes.ask(op, args, stop, report)
    if net_helper.in_use():
        return net_helper.ask(op, args, stop, report)
    try:
        return ops.prepare(op, args)(stop, report)
    except CaptureError as exc:
        # The driver sends through Ethernet and Wi-Fi adapters. Behind some VPNs only a connection gets out.
        if exc.code != "network" or op != "tcp_syn" or args.get("os_probe"):
            raise
        return plain_probes.ask(op, args, stop, report)


def ask(op: str, stop: Optional[threading.Event] = None, on_fact: Callable[[list], None] = lambda _fact: None,
        **args: Any) -> dict:
    """One question of nethelper.ops: arp_sweep, tcp_syn, udp_probe. Raises CaptureError when it could not be
    asked, and ops.Refused (a ValueError) when it makes no sense."""
    def report(facts: list, missed: int = 0, seconds: float = 0.0) -> None:
        for fact in facts:
            on_fact(fact)
    return _put(op, args, stop or threading.Event(), report)


class Capture:
    """Listens until stop(). Its shape is scapy's AsyncSniffer, which it replaced.

    start() raises nothing: a missing driver or right shows up in `exception`, and unread it looks like a
    quiet network. utils_net.capture_failure() reads it. `missed` counts frames that came too fast, and
    `counted_s` the seconds that the "flows" or "frames" so far were counted in. Who needs both to fit
    the facts reads them with `telling` held.
    """

    def __init__(self, what: str, on_fact: Callable[[list], None], iface: str = "", ask: bool = False,
                 on_failure: Optional[Callable[[str], None]] = None) -> None:
        """what: "arp", "stp", "lldp", "dns", "dhcp", "flows" or "frames". ask=True, for "dhcp", asks for an
        address first, so that every DHCP server on the network speaks up. on_failure(why) is called on
        the capture's own thread, as on_fact is."""
        self.thread: Optional[threading.Thread] = None
        self.exception: Optional[BaseException] = None
        self.missed, self.counted_s = 0, 0.0
        self.telling = threading.Lock()
        self._what, self._on_fact, self._ask, self._on_failure = what, on_fact, ask, on_failure
        self._where = {"iface": iface} if iface else {}
        self._stop = threading.Event()

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def _report(self, facts: list, missed: int = 0, seconds: float = 0.0) -> None:
        with self.telling:
            self.missed += missed
            self.counted_s += seconds
            for fact in facts:
                try:
                    self._on_fact(fact)
                except Exception:
                    _log.debug("a %s fact could not be judged", self._what, exc_info=True)

    def _run(self) -> None:
        try:
            if self._ask:
                _put("dhcp_discover", {"seconds": 3600, **self._where}, self._stop, self._report)
            while not self._ask and not self._stop.is_set():
                _put("listen", {"what": self._what, "seconds": _A_DAY, **self._where}, self._stop, self._report)
        except Exception as exc:
            _log.info("listening for %s ended: %s: %s", self._what, type(exc).__name__, exc)
            self.exception = exc
            if self._on_failure is not None:
                self._on_failure(capture_failure(self))

    def start(self) -> None:
        self.exception, self.missed, self.counted_s = None, 0, 0.0
        self._stop.clear()
        thread = threading.Thread(target=self._run, name=f"capture-{self._what}", daemon=True)
        thread.start()
        self.thread = thread        # only now can stop(), from another thread, wait for it

    def stop(self, join: bool = True) -> None:
        self._stop.set()
        if join:
            self.join(3)

    def wait(self, seconds: float, stop: threading.Event) -> str:
        """Let it listen for so long, or until `stop`. Returns why it ended, "" while it goes on."""
        until = time.monotonic() + seconds
        while self.exception is None and not stop.is_set() and time.monotonic() < until:
            stop.wait(min(0.5, max(0.0, until - time.monotonic())))
        return capture_failure(self)

    def join(self, timeout: Optional[float] = None) -> None:
        if self.thread is not None and self.thread is not threading.current_thread():
            self.thread.join(timeout)
