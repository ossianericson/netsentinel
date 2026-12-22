"""
alert_engine_internet.py — _AlertInternetMixin: the INTERNET_DOWN rule.

An outage of the internet connection raised no alert of its own: the router still
answers, and the internet test addresses are not devices anyone watches.

One Critical alert once every internet test address failed two checks in a row, and one
recovery. It stays silent when the outage is something else:
  • this PC is off its network                  — the monitor reports ``off_network``
  • the internet works, the addresses are blocked — ``evidence`` in the cycle
  • the addresses never answered on this network  — nothing went down
  • the router itself is down                   — Host Down reports that, and the router
    gets a few minutes afterwards to reconnect to the provider

Fed with the internet monitor's cycles only (``availability_monitor.cycle_payload``,
``"internet": True``); cycles about home devices are ignored.

Architecture rules observed:
  • Pure Python — no PyQt6, no ui/ imports (ARCH RULE 1).
  • No MetricStore access.
"""
from __future__ import annotations

import time
from typing import Dict, List, Optional

from modules.alert_engine_cycle import _is_internet_host, format_outage
from modules.alert_types import AlertFired

# Two, like every other outage in the app: one failed check is a hiccup.
_CHECKS = 2
# A router that restarts answers this PC before it is connected to the provider again.
_ROUTER_RESTART_S = 300
# Checks run once a minute. A longer gap means this PC was asleep or the app was closed,
# so the time in between was not measured.
_MAX_GAP_S = 300
# The part of the alert key after the rule name.
INTERNET_KEY = "internet"


class _AlertInternetMixin:
    """Mixin for AlertEngine providing evaluate_internet_checks()."""

    # INTERNET_DOWN — {INTERNET_KEY: ts of the first failed check} while an alert is open
    _internet_down_since: Dict[str, int]
    _internet_streak: int = 0
    _internet_first_fail: int = 0
    _internet_last_ts: Optional[int] = None
    _internet_unmeasured: bool = False        # the outage's start or part of it was not seen
    _internet_worked: bool = False            # seen working since the app started
    _router_down_ts: Optional[int] = None

    def evaluate_internet_checks(self, cycle: dict) -> List[AlertFired]:
        """INTERNET_DOWN for one availability cycle. Returns what fired."""
        if not cycle.get("internet"):
            return []
        now = int(cycle.get("ts") or time.time())
        last, self._internet_last_ts = self._internet_last_ts, now
        if last is None or now - last > _MAX_GAP_S:
            self._internet_streak = 0
            self._internet_unmeasured = True
        if cycle.get("off_network"):
            self._internet_streak = 0
            self._internet_unmeasured = True
            return []

        rtts = {h: r for h, r in (cycle.get("rtts") or {}).items() if _is_internet_host(h)}
        if not rtts:
            return []
        if any(r >= 0 for r in rtts.values()) or self._internet_works_anyway(cycle):
            self._internet_worked = True
            self._internet_streak = 0
            return self._internet_is_back(now)
        if INTERNET_KEY not in self._internet_down_since and self._router_explains_it(cycle, now):
            self._internet_streak = 0
            return []
        self._internet_streak += 1
        if self._internet_streak == 1:
            self._internet_first_fail = now
        if self._internet_streak < _CHECKS:
            return []
        if not self._internet_worked and not any(self._has_answered(h) for h in rtts):
            return []
        return self._internet_is_down(cycle, sorted(rtts), now)

    @staticmethod
    def _internet_works_anyway(cycle: dict) -> bool:
        from modules.probe_reachability import SUFFICIENT_EVIDENCE
        return bool(SUFFICIENT_EVIDENCE & set(cycle.get("evidence") or ()))

    def _router_explains_it(self, cycle: dict, now: int) -> bool:
        """The router is down and Host Down says so, or it has only just come back."""
        router = cycle.get("router") or ""
        if cycle.get("router_answers") is False and self._host_down_reports(router):
            self._router_down_ts = now
            return True
        return (self._router_down_ts is not None
                and now - self._router_down_ts < _ROUTER_RESTART_S)

    def _host_down_reports(self, host: str) -> bool:
        """Will Host Down speak about `host`? If not, this alert has to."""
        return (bool(host)
                and host in self._confirmed_state          # it is being checked right now
                and self._host_down_rule_covers(host)
                and self._has_answered(host)
                and not self._out_of_scope(host, "HOST_DOWN"))

    def _internet_is_down(self, cycle: dict, hosts: List[str], now: int) -> List[AlertFired]:
        rule = self._internet_rule()
        if rule is None:
            return []
        answers = cycle.get("router_answers")
        if answers:
            where = ("Your router answers, but nothing beyond it does, so the problem is "
                     "between your router and your provider.")
        elif answers is False:
            where = "Your router does not answer this PC either, so check that first."
        else:
            where = f"None of the test addresses answers ({', '.join(hosts)})."
        alert = self._fire_if_cooled(
            rule, INTERNET_KEY, now,
            message=self._append_action(
                f"Your internet connection is down. {where}", rule.rule_type),
            severity="CRITICAL",
            value=None,
        )
        if alert is None:
            return []
        self._internet_down_since.setdefault(INTERNET_KEY, self._internet_first_fail)
        if self._on_alert:
            self._on_alert(alert)
        return [alert]

    def _internet_is_back(self, now: int) -> List[AlertFired]:
        since = self._internet_down_since.pop(INTERNET_KEY, None)
        unmeasured, self._internet_unmeasured = self._internet_unmeasured, False
        rule = self._internet_rule()
        if since is None or rule is None:
            return []
        text = "Your internet connection is back"
        # Asleep or closed during the outage: the length is not known, so none is given.
        text += "." if unmeasured else f" after {format_outage(now - since)}."
        resolution = self._fire_resolution(
            rule, INTERNET_KEY, now, message=text,
            downtime_s=None if unmeasured else now - since,
        )
        if resolution is None:
            return []
        if self._on_alert:
            self._on_alert(resolution)
        return [resolution]

    def _internet_rule(self):
        return next((r for r in self._rules
                     if r.rule_type == "INTERNET_DOWN" and r.enabled), None)
