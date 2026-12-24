"""
internet_state.py — does the internet work right now? One answer for the whole app.

The status bar, the banner and Home each judged for themselves, so without internet the
first screen read "All clear", "Offline" and "No internet connection detected" at once, and
one lost ping to the last test address read "Offline" on a connection that was fine.

  * Any answer from the internet proves that it works.
  * "down" takes two thorough checks in a row in which nothing answered: not one lost ping,
    and not a test address that this network blocks.

Pure Python — no PyQt imports, no MetricStore.
"""
from __future__ import annotations

import ipaddress
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

__all__ = ["InternetCheck", "InternetState", "check_internet", "is_internet_host", "ASK_AGAIN_S"]

UNKNOWN, UP, SLOW, DOWN = "", "up", "slow", "down"

_CONFIRM = 2        # like every other outage in the app: one failed check is a hiccup
ASK_AGAIN_S = 5     # a failed check is repeated after this long, not after the usual 30 s


@dataclass(frozen=True)
class InternetCheck:
    """What one thorough check found."""

    works: bool
    router_answers: Optional[bool] = None   # asked only when nothing beyond it answers
    has_router: bool = True                 # False: this PC has no route out at all


def is_internet_host(host: str) -> bool:
    """A public address or a name: a target on the internet, not in the home."""
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return "." in host and not host.endswith((".local", ".lan", ".home"))


def check_internet() -> InternetCheck:
    """One thorough check, the quickest question first. Blocks for seconds when offline.

    An address that this network blocks must not read as an outage, so it takes silence from
    all of them: the reference sites on port 443, the ping addresses and the web check.
    """
    from modules.layer_watch_probes import _web_check
    from modules.network_logger import _ping_once
    from modules.probe_reachability import router_answers
    from modules.probe_settings import load_probe_settings
    from modules.utils_net import tcp_probe

    probes = load_probe_settings()
    if any(tcp_probe(host, 443)[0] for host in probes.internet_reference_hosts):
        return InternetCheck(works=True)
    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="internet-check") as pool:
        router = pool.submit(router_answers)
        pings = [pool.submit(_ping_once, host) for host in probes.availability_hosts[:2]]
        web = pool.submit(_web_check, probes.web_url)
        if any(p.result() >= 0 for p in pings) or web.result():
            return InternetCheck(works=True)
        address, answers = router.result()
    return InternetCheck(works=False, router_answers=answers, has_router=bool(address))


class InternetState:
    """"" (not known yet) | "up" | "slow" | "down", from every check that reaches out."""

    def __init__(self) -> None:
        self.now = UNKNOWN
        self._pings: Dict[str, str] = {}      # test address → its newest "OK" | "SLOW" | "FAIL"
        self._failed = 0
        self._last: Optional[InternetCheck] = None

    def on_ping(self, host: str, status: str) -> bool:
        """The Network Logger pinged ``host``. True when nothing answers it any more, so a
        thorough check is due now."""
        self._pings[host] = status
        answers = set(self._pings.values())
        if "OK" in answers:
            self._works(UP)
        elif "SLOW" in answers:
            self._works(SLOW)
        else:
            return self.now != DOWN
        return False

    def on_check(self, check: InternetCheck) -> None:
        """A thorough check (``check_internet``) has finished."""
        if check.works:
            self._works(SLOW if self.now == SLOW else UP)
            return
        self._pings.clear()                   # an old answer says nothing about now
        self._failed += 1
        self._last = check
        if self._failed >= _CONFIRM:
            self.now = DOWN

    def _works(self, how: str) -> None:
        self._failed = 0
        self.now = how

    @property
    def in_doubt(self) -> bool:
        """The last check failed and nothing has confirmed it yet: ask again soon."""
        return 0 < self._failed < _CONFIRM

    @property
    def on_a_network(self) -> bool:
        return self._last is None or self._last.has_router

    @property
    def trouble(self) -> Optional[Tuple[str, str]]:
        """(what is wrong, what to do about it) while nothing on the internet answers."""
        if self.now != DOWN or self._last is None:
            return None
        if not self._last.has_router:
            return ("this PC is not connected to a router",
                    "Check that Wi-Fi is on or that the network cable is plugged in.")
        if self._last.router_answers:
            why = ("Your router answers, but nothing beyond it does. Restart the router; if "
                   "that does not help, ask your internet provider.")
        elif self._last.router_answers is False:
            why = "Your router does not answer either, so check that first."
        else:
            why = "Open What's Wrong? to find out where it stops."
        return "no internet connection", why
