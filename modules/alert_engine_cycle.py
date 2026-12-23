"""
alert_engine_cycle.py — _AlertCycleMixin: availability-cycle rule evaluation.

Extracted from alert_engine.py (RULE-AH1: 780-line budget, that file was at
762) so the Signal Quality Phase 4 signals have somewhere to land. Pure move:
every method below is byte-for-byte the one that lived in alert_engine.py at
55db5f2, and AlertEngine inherits this mixin so every existing call site —
including `AlertEngine._count_transitions(...)` and `eng._eval_rule_for_host(...)`
in the test suite — resolves unchanged.

The seam is the *cycle*: everything here is driven by one
AvailabilityMonitor.run_cycle() result and nothing else calls into it.
`_eval_rule_for_host()` and `_count_transitions()` have no callers outside this
set, and the two Phase 3 setters travel with the machinery they configure —
the `_MaintenanceSuppressionMixin` precedent, where the setter lives beside its
predicate while `__init__` keeps the field initialisation.

Provides:
  evaluate_cycle()                — the whole per-cycle pass: state history,
                                    flap rebuild, edge-gate feed, per-rule
                                    evaluation, HOST_DOWN consolidation, and
                                    resolution of recovered hosts
  set_availability_edge_trigger() — Phase 3 edge-triggered HOST_DOWN
  set_duplicate_outage_suppression() — Phase 3 one-outage-one-name

Stays in alert_engine.py: _fire_if_cooled / _fire_resolution / _append_action
(shared by every evaluate_* family, not just this one), the acknowledgement
holds, and evaluate_tracker_result().

Architecture rules observed:
  • Pure Python — no PyQt6, no ui/ imports (ARCH RULE 1).
"""
from __future__ import annotations

import ipaddress
import json
import logging
import time
from typing import Callable, Dict, List, Optional

from modules.alert_types import NETWORK_KEY, AlertFired, AlertRule
from modules.evidence import EvidenceGate
from modules.alert_engine_routing import RULE_CTA

_log = logging.getLogger(__name__)


def _format_duration(seconds: int) -> str:
    """How long a condition lasted, for recovery text: 2h 5m / 4m 10s / 40s."""
    mins, secs = divmod(int(seconds), 60)
    if mins >= 60:
        return f"{mins // 60}h {mins % 60}m"
    if mins > 0:
        return f"{mins}m {secs}s"
    return f"{secs}s"


def format_outage(seconds: int) -> str:
    """How long a device was gone, in words a household reads: "less than a
    minute" / "34 min" / "2 h 5 min" / "3 h" (alert model v3 recovery text)."""
    mins = int(seconds) // 60
    if mins < 1:
        return "less than a minute"
    if mins < 60:
        return f"{mins} min"
    hours, mins = divmod(mins, 60)
    return f"{hours} h {mins} min" if mins else f"{hours} h"


def _is_internet_host(host: str) -> bool:
    """A public address or a name: a target on the internet, not in the home."""
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return "." in host and not host.endswith((".local", ".lan", ".home"))


# Failed checks in a row (minutes) before a phone, tablet or watch counts as offline.
_HANDHELD_CHECKS = 10
# Devices that went silent this close together (seconds) are one outage, even when the second
# failed check, or a phone's tenth, comes later.
_SAME_OUTAGE_S = 180


class _AlertCycleMixin:
    """Mixin for AlertEngine providing availability-cycle rule evaluation."""

    _handheld_checker: Optional[Callable[[str], bool]] = None
    _outage_first_miss: int = 0     # when the open group outage began

    # ── Signal Quality Phase 3 ────────────────────────────────────────────────

    def set_availability_edge_trigger(self, min_consecutive: Optional[int]) -> None:
        """Fire HOST_DOWN once per outage episode instead of once per cycle.

        `min_consecutive` = how many consecutive DOWN observations confirm an
        episode; the alert fires on that observation and then stays silent until
        the host recovers. `None` restores the legacy level-triggered path,
        which re-fires every `cooldown_s` for as long as the host stays down —
        measured at 1,637 firings against 164 resolutions on the reference
        network, ~240 alerts for one overnight outage.

        Note this does **not** change what is recorded; `device_state` still
        gets a row per cycle. It changes only how often the app *claims*.
        """
        self._availability_gate = (
            None if min_consecutive is None
            else EvidenceGate(min_consecutive=int(min_consecutive))
        )

    def set_outage_confirmation(self, checks: int) -> None:
        """How many failed checks in a row make an outage (1 = every lost ping).

        Until then the host keeps its last confirmed state, for every rule here:
        a phone or a busy router that misses one ping did not go offline.
        """
        self._outage_checks = max(1, int(checks))

    def set_handheld_checker(self, checker: Optional[Callable[[str], bool]]) -> None:
        """callable(host) -> is it a phone, tablet or watch. These sleep: they skip pings for
        minutes while lying on the table, so they are offline after `_HANDHELD_CHECKS` failed
        checks in a row, and single lost pings never make them "flapping"."""
        self._handheld_checker = checker

    def _is_handheld(self, host: str) -> bool:
        if self._handheld_checker is None:
            return False
        try:
            return bool(self._handheld_checker(host))
        except Exception:
            # Unknown must not delay an alert.
            _log.debug("device type lookup failed for %s", host, exc_info=True)
            return False

    def set_answer_history(self, checker: Optional[Callable[[str], bool]]) -> None:
        """callable(host) -> has it answered a ping lately. A host that never does
        (many routers, Windows with its firewall on) did not "go offline"."""
        self._answer_history = checker

    def set_lan_check(self, checker: Optional[Callable[[List[str]], bool]]) -> None:
        """callable(hosts) -> can this PC be on their network at all. Asked only when
        every host fails: no Wi-Fi, or a laptop taken elsewhere, is not their outage."""
        self._lan_check = checker

    def _confirmed_states(self, states: Dict[str, str], now: int) -> Dict[str, str]:
        """`states` with a DOWN that is not confirmed yet held at the last state."""
        out: Dict[str, str] = {}
        for host, state in states.items():
            if state != "DOWN":
                self._down_streak.pop(host, None)
                self._first_miss.pop(host, None)
                self._answered.add(host)
            else:
                streak = self._down_streak.get(host, 0) + 1
                self._down_streak[host] = streak
                if streak == 1:
                    self._first_miss[host] = now
                needed = self._outage_checks
                if needed > 1 and streak >= needed and self._is_handheld(host):
                    needed = _HANDHELD_CHECKS
                if streak < needed and self._confirmed_state.get(host) != "DOWN":
                    state = self._confirmed_state.get(host, "")
            self._confirmed_state[host] = state
            if state:
                out[host] = state
        return out

    def _has_answered(self, host: str) -> bool:
        """False only when the history is readable and holds no answer from `host`."""
        if host in self._answered or self._answer_history is None:
            return True
        try:
            answered = bool(self._answer_history(host))
        except Exception:
            # Never let a lookup error hide a real outage.
            _log.debug("answer history lookup failed for %s", host, exc_info=True)
            return True
        if answered:
            self._answered.add(host)
        return answered

    def set_class_model(self, enabled: bool) -> None:
        """Alert model v3 (RULE-ALERT3): Insight alerts are capped at Warning,
        and Packet Loss is a Warning that leaves a full outage to Host Down —
        at cycle level "no reply" and "DOWN" are one observation, and the
        outage already has its Critical notice under Host Down."""
        self._class_model = bool(enabled)

    # Alert model v3 wording: host -> user-facing name (None = no usable name).
    _device_namer: Optional[Callable[[str], Optional[str]]] = None

    def set_device_namer(self, namer: Optional[Callable[[str], Optional[str]]]) -> None:
        """Name devices in alert text: "Living-room TV (192.168.68.51)".

        Only the message changes; `host` stays the address or MAC, so the
        cooldown and acknowledgement keys are untouched.
        """
        self._device_namer = namer

    def _device_label(self, host: str) -> str:
        """`host` as alert text: "Name (host)" when the namer knows it."""
        if self._device_namer is None:
            return host
        try:
            name = self._device_namer(host)
        except Exception:
            # A failed lookup must never cost the alert itself: show the address.
            _log.debug("device name lookup failed for %s", host, exc_info=True)
            name = None
        return f"{name} ({host})" if name and name != host else host

    def set_duplicate_outage_suppression(self, enabled: bool) -> None:
        """Stop reporting one unreachable host under two rule names.

        `HOST_DOWN` (state == "DOWN") and `LOSS_THRESHOLD` (rtt < 0) fire from
        the same cycle for the same fact — 1,637 + 806 firings describing one
        condition on the reference network. When enabled, LOSS_THRESHOLD yields
        to HOST_DOWN, but only where an enabled HOST_DOWN rule actually covers
        that host: a user running LOSS_THRESHOLD alone must lose nothing.
        """
        self._suppress_duplicate_outage = bool(enabled)

    # ── The cycle pass ────────────────────────────────────────────────────────

    def evaluate_cycle(self, cycle_result: dict) -> List[AlertFired]:
        """
        Evaluate rules against a CycleResult-style dict:
          {"ts": int, "states": {host: state}, "rtts": {host: rtt_ms}}

        Returns fired alerts (also calls on_alert for each).
        """
        fired: List[AlertFired] = []
        states: Dict[str, str]   = cycle_result.get("states", {})
        rtts:   Dict[str, float] = cycle_result.get("rtts",   {})
        now = cycle_result.get("ts") or int(time.time())

        if cycle_result.get("off_network"):   # the monitor's own finding; no states come with it
            self._down_streak.clear()
            return fired
        if (self._lan_check is not None and states
                and all(s == "DOWN" for s in states.values())
                and not self._lan_check(list(states))):
            for host in states:
                self._down_streak.pop(host, None)
            return fired   # this PC is off their network: says nothing about them
        if self._outage_checks > 1:
            # A monitor that waits for a second failed check (signal_quality_v2) still says
            # UP on the first. The lost ping itself is in the RTT, and counts here.
            states = {h: "DOWN" if rtts.get(h, 0.0) < 0 else s for h, s in states.items()}
        else:
            states = dict(states)
        self._append_history(self._raw_history, states, now)
        for host in cycle_result.get("rechecked") or ():   # it answered when asked once more
            states[host] = cycle_result["states"].get(host, "UP")
        states = self._confirmed_states(states, now)

        # Record state history and rebuild flapping set before evaluating rules
        self._update_state_history(states, now)
        self._rebuild_flapping_hosts(now)

        # ── Phase 3: feed the edge gate from the OBSERVATION, before any rule
        # runs. Driving it from whether an alert was emitted instead would let
        # a downstream suppression (scope, maintenance, cooldown, ack hold)
        # re-arm the edge, so re-opening scope mid-outage would manufacture a
        # fresh "has gone offline" claim for an outage that started hours ago.
        if self._availability_gate is not None:
            for _host, _state in states.items():
                self._availability_gate.observe(_host, _state == "DOWN", now)

        # ── S4-1: resolution — hosts that were down but are now UP ───────────
        down_alerts: List[AlertFired] = []

        for rule in self._rules:
            if not rule.enabled:
                continue
            hosts_to_check = (
                [rule.host] if rule.host and rule.host in states
                else list(states.keys()) if rule.host is None
                else []
            )
            for host in hosts_to_check:
                alert = self._eval_rule_for_host(rule, host, states, rtts, now)
                if alert:
                    if alert.rule_type == "HOST_DOWN":
                        down_alerts.append(alert)
                        # Track when this host went down for downtime calc
                        self._host_down_since.setdefault(host, self._first_miss.get(host, now))
                    else:
                        if alert.rule_type == "LOSS_THRESHOLD":
                            self._loss_since.setdefault(host, now)
                        elif alert.rule_type == "FLAP":
                            self._flap_since.setdefault(host, now)
                        fired.append(alert)
                        if self._on_alert:
                            self._on_alert(alert)

        # ── S4-3: consolidation — several devices at once is one outage ───────
        down_alerts = self._without_open_outage(down_alerts)
        # _down_streak: a phone that is still given its ten checks does not answer either
        nothing_answers = self._class_model and len(down_alerts) >= 2 and all(
            h in self._down_streak for h in states)
        if len(down_alerts) >= self._consolidation_threshold or nothing_answers:
            consolidated = self._network_outage_alert(down_alerts, nothing_answers, now)
            self._outage_group |= {a.host for a in down_alerts}
            self._host_down_since.setdefault(NETWORK_KEY, now)
            self._outage_first_miss = min(self._first_miss.get(a.host, now) for a in down_alerts)
            fired.append(consolidated)
            if self._on_alert:
                self._on_alert(consolidated)
        else:
            for alert in down_alerts:
                fired.append(alert)
                if self._on_alert:
                    self._on_alert(alert)

        closed = self._close_network_outage(states, now)
        if closed:
            fired.append(closed)
            if self._on_alert:
                self._on_alert(closed)
        fired.extend(self._close_flapping(states, now))

        # ── S4-1: resolution — check hosts that recovered ─────────────────────
        # A host that answers again is back online even if it answers slowly
        # (DEGRADED): availability_monitor already emits RECOVERED for DOWN→DEGRADED,
        # and uptime counts it as up (trust week, D6).
        from modules.metric_store_schema import REACHABLE_STATES
        recovered = [
            h for h in list(self._host_down_since)
            if states.get(h) in REACHABLE_STATES
        ]
        for host in recovered:
            down_ts = self._host_down_since.pop(host)
            if host in self._outage_group:
                # Its outage was announced for the group, and so is its return.
                self._outage_group.discard(host)
                self._forget_host_down(host)
                continue
            # This site sits outside the rule loop above, so the rule must be
            # looked up explicitly — it may have been disabled while the host
            # was down, in which case there is no rule left to attribute the
            # resolution to.
            rule = next(
                (r for r in self._rules if r.rule_type == "HOST_DOWN" and r.enabled), None
            )
            if rule is None:
                continue
            downtime = now - down_ts
            resolution = self._fire_resolution(
                rule, host, now,
                message=(
                    f"{self._device_label(host)} is back online after "
                    f"{format_outage(downtime)}."
                    if self._class_model else
                    f"{host} is back online — was unreachable for "
                    f"{_format_duration(downtime)}."
                ),
                downtime_s=downtime,
                cta_page=RULE_CTA["HOST_DOWN"],
                cta_filter=host,
            )
            if resolution:
                fired.append(resolution)
                if self._on_alert:
                    self._on_alert(resolution)

        # ── LOSS_THRESHOLD resolution — a host that answers again ─────────────
        # Only a measured RTT closes it: a host absent from this cycle has not
        # been heard from, which is not the same as answering again.
        for host in [h for h in list(self._loss_since) if rtts.get(h, -1.0) >= 0]:
            loss_ts = self._loss_since.pop(host)
            rule = next(
                (r for r in self._rules
                 if r.rule_type == "LOSS_THRESHOLD" and r.enabled
                 and (r.host is None or r.host == host)),
                None,
            )
            if rule is None:
                continue
            downtime = now - loss_ts
            resolution = self._fire_resolution(
                rule, host, now,
                message=(
                    f"{self._device_label(host)} is responding again — packets were being lost for "
                    f"{_format_duration(downtime)}."
                ),
                downtime_s=downtime,
                cta_page=RULE_CTA["LOSS_THRESHOLD"],
                cta_filter=host,
            )
            if resolution:
                fired.append(resolution)
                if self._on_alert:
                    self._on_alert(resolution)

        return fired

    # ── One outage of several devices ─────────────────────────────────────────

    def _without_open_outage(self, down_alerts: List[AlertFired]) -> List[AlertFired]:
        """`down_alerts` minus the devices that went silent together with the group outage
        that is open now. They join it: its recovery names the ones that stay away."""
        if NETWORK_KEY not in self._host_down_since or not self._outage_group:
            return down_alerts
        rest = []
        for alert in down_alerts:
            first_miss = self._first_miss.get(alert.host, 0)
            if abs(first_miss - self._outage_first_miss) <= _SAME_OUTAGE_S:
                self._outage_group.add(alert.host)
            else:
                rest.append(alert)
        return rest

    def _network_outage_alert(
        self, down_alerts: List[AlertFired], nothing_answers: bool, now: int,
    ) -> AlertFired:
        """One alert for devices that went down together, saying what that shows."""
        n = len(down_alerts)
        hosts_str = ", ".join(self._device_label(a.host) for a in down_alerts[:8])
        extra = f" (+{n - 8} more)" if n > 8 else ""
        if all(_is_internet_host(a.host) for a in down_alerts):
            what = (f"{n} internet addresses stopped answering at the same time — "
                    f"your internet connection may be down.")
            steps = "→ Check your router and modem  → Check your ISP status page"
            page: Optional[str] = "DNS & Stability"
        elif nothing_answers:
            what = f"Nothing on your network answers this PC — {n} devices stopped at the same time."
            steps = "→ Check that your router has power  → Check this PC's Wi-Fi or cable"
            page = RULE_CTA["HOST_DOWN"]
        else:
            what = f"{n} devices went offline at the same time."
            steps = "→ Check the switch, mesh point or access point they share"
            page = RULE_CTA["HOST_DOWN"]
        return AlertFired(
            rule_name=down_alerts[0].rule_name,
            rule_type="HOST_DOWN",
            host=NETWORK_KEY,
            message=f"{what}  Affected: {hosts_str}{extra}.  {steps}",
            severity="CRITICAL",
            ts=now,
            cta_page=page,
            cta_filter=None,
        )

    def _close_network_outage(self, states: Dict[str, str], now: int) -> Optional[AlertFired]:
        """The recovery of a group outage, once more than half of it answers again.

        After a restart the group is not known; then a cycle in which most devices of
        the home network answer closes it.
        """
        since = self._host_down_since.get(NETWORK_KEY)
        if since is None:
            return None
        group = self._outage_group or {h for h in states if not _is_internet_host(h)}
        still = sorted(h for h in group if states.get(h, "DOWN") == "DOWN")
        if not group or 2 * len(still) >= len(group):
            return None
        del self._host_down_since[NETWORK_KEY]
        known_group = bool(self._outage_group)
        for host in group - set(still):
            if host in self._outage_group:
                self._host_down_since.pop(host, None)
                self._forget_host_down(host)
        self._outage_group = set()
        rule = next((r for r in self._rules if r.rule_type == "HOST_DOWN" and r.enabled), None)
        if rule is None:
            return None
        text = f"Your network is answering again after {format_outage(now - since)}."
        if known_group and still:
            text += f" Still offline: {', '.join(self._device_label(h) for h in still[:8])}."
        return self._fire_resolution(
            rule, NETWORK_KEY, now, message=text, downtime_s=now - since,
            cta_page=RULE_CTA["HOST_DOWN"],
        )

    def _forget_host_down(self, host: str) -> None:
        """Close `host`'s own Host Down incident without a message."""
        for rule in self._rules:
            if rule.rule_type == "HOST_DOWN":
                self._open_incidents.discard(f"{rule.name}::{host}")
                self.clear_ack_hold(rule.name, host)

    def _close_flapping(self, states: Dict[str, str], now: int) -> List[AlertFired]:
        """End a flapping episode once the device kept one state for a whole window."""
        out: List[AlertFired] = []
        for host in [h for h in self._flap_since if h in states]:
            rule = next((r for r in self._rules if r.rule_type == "FLAP" and r.enabled
                         and r.host in (None, host)), None)
            window_s = rule.flap_window_s if rule else 0
            history = self._raw_history.get(host, [])
            if states[host] == "DOWN" or self._count_transitions(history, window_s, now):
                continue   # still changing, or down for good (Host Down says so)
            since = self._flap_since.pop(host)
            if rule is None:
                continue
            resolution = self._fire_resolution(
                rule, host, now,
                message=f"{self._device_label(host)} has been steady for "
                        f"{format_outage(window_s)}.",
                downtime_s=now - since,
                cta_page=RULE_CTA["FLAP"],
                cta_filter=host,
            )
            if resolution:
                out.append(resolution)
                if self._on_alert:
                    self._on_alert(resolution)
        return out

    # ── Per-rule evaluation ───────────────────────────────────────────────────

    def _eval_rule_for_host(
        self,
        rule: AlertRule,
        host: str,
        states: Dict[str, str],
        rtts:   Dict[str, float],
        now: int,
    ) -> Optional[AlertFired]:
        rt = rule.rule_type
        rtt = rtts.get(host, -1.0)
        state = states.get(host, "")

        if rt == "RTT_THRESHOLD":
            if rtt >= 0 and rtt > rule.threshold_ms:
                return self._fire_if_cooled(
                    rule, host, now,
                    message=self._append_action(
                        f"{self._device_label(host)} is responding slowly ({rtt:.0f} ms, normally under "
                        f"{rule.threshold_ms:.0f} ms) — this may affect video calls "
                        f"and real-time applications.",
                        rt,
                    ),
                    severity="WARNING",
                    value=rtt,
                )
        elif rt == "LOSS_THRESHOLD":
            # Loss is expressed as loss_pct in metric_store but only rtt=-1
            # signals a dropped packet at cycle level; detailed loss comes from
            # store history. For cycle-level we treat rtt < 0 as 100% loss.
            if rtt < 0 and (self._outage_checks == 1 or state == "DOWN"):
                # Phase 3: one outage, one name. `state == "DOWN"` and
                # `rtt < 0` are the same observation at cycle level, so when
                # HOST_DOWN is already speaking about this host, saying it
                # again under a second rule name is duplication, not coverage.
                if (
                    (self._suppress_duplicate_outage or self._class_model)
                    and state == "DOWN"
                    and self._host_down_rule_covers(host)
                ):
                    return None
                return self._fire_if_cooled(
                    rule, host, now,
                    message=self._append_action(
                        f"{self._device_label(host)} is not responding — packets are being lost. "
                        f"Check cables and power to this device.",
                        rt,
                    ),
                    severity="WARNING" if self._class_model else "CRITICAL",
                    value=100.0,
                )
        elif rt == "HOST_DOWN":
            if state != "DOWN":
                self._outage_untold.discard(host)
            elif (host in self._flapping_hosts
                    or host in self._mesh_offline_hosts        # the mesh alert names it
                    or self._is_dependency_suppressed(host, states)):
                self._outage_untold.add(host)
            elif self._has_answered(host):
                admits, evidence = self._availability_evidence(host)
                # The edge gate admits one check per outage. If that one was held back
                # (above, or by a maintenance window, a cooldown or the first seconds after
                # start), the outage would never be told; an open incident goes on to its
                # daily reminder.
                if not (admits or host in self._outage_untold
                        or f"{rule.name}::{host}" in self._open_incidents):
                    return None
                alert = self._fire_if_cooled(
                    rule, host, now,
                    message=self._append_action(
                        f"{self._device_label(host)} went offline and is not "
                        f"answering pings."
                        if self._class_model else
                        f"{host} has gone offline and is not responding to pings.",
                        rt,
                    ),
                    severity="CRITICAL",
                    value=None,
                )
                # Schema v22: carry the corroboration through to
                # alert_fired, so history records WHY the claim was made and
                # relevance.py can rank it. None when no gate is installed
                # (the legacy level-triggered path), which relevance treats
                # as neutral rather than as low confidence.
                if alert is None and not self._out_of_scope(host, rt, rule.min_tier):
                    self._outage_untold.add(host)
                else:                                     # told, or not to be told at all
                    self._outage_untold.discard(host)
                if alert is not None and evidence is not None:
                    alert.confidence = evidence.confidence
                    alert.evidence_json = json.dumps({
                        "observations": evidence.observations,
                        "consecutive":  evidence.consecutive,
                        "window_s":     evidence.window_s,
                        "basis":        evidence.basis,
                    })
                return alert
        elif rt == "HOST_DEGRADED":
            if state == "DEGRADED":
                return self._fire_if_cooled(
                    rule, host, now,
                    message=self._append_action(
                        f"{self._device_label(host)} is responding slowly ({rtt:.0f} ms) — "
                        f"network performance may be degraded.",
                        rt,
                    ),
                    severity="WARNING",
                    value=rtt,
                )
        elif rt == "FLAP":
            transitions = self._flap_transitions(host, rule, now)
            if transitions:
                mins = rule.flap_window_s // 60
                return self._fire_if_cooled(
                    rule, host, now,
                    message=self._append_action(
                        f"{self._device_label(host)} keeps going online and offline "
                        f"({transitions} time{'s' if transitions != 1 else ''} "
                        f"in {mins} minute{'s' if mins != 1 else ''}) — "
                        f"check the connection or cable.",
                        rt,
                    ),
                    severity="WARNING",
                    value=float(transitions),
                )
        return None

    def _availability_evidence(self, host: str):
        """Phase 3 edge check, returning `(admits, Evidence | None)`.

        Evidence is None whenever no gate is installed — the legacy
        level-triggered path is bit-for-bit unchanged and has nothing to say
        about corroboration, which is different from saying it is unconvincing.
        """
        gate = self._availability_gate
        if gate is None:
            return True, None
        return gate.admit(host)

    def _availability_admits(self, host: str) -> bool:
        """Boolean form of _availability_evidence(), kept for existing callers."""
        gate = self._availability_gate
        if gate is None:
            return True
        return gate.admit(host)[0]

    def _host_down_rule_covers(self, host: str) -> bool:
        """True when an enabled HOST_DOWN rule would evaluate `host`.

        Mirrors the `hosts_to_check` selection in evaluate_cycle(): a rule with
        `host=None` covers every host, one with an explicit host covers only it.
        """
        return any(
            r.enabled
            and r.rule_type == "HOST_DOWN"
            and (r.host is None or r.host == host)
            for r in self._rules
        )

    # ── State history / flap detection / dependency suppression ───────────────

    def _update_state_history(self, states: Dict[str, str], now: int) -> None:
        """Append current states to per-host history and trim to 24h."""
        self._append_history(self._state_history, states, now)

    @staticmethod
    def _append_history(history: Dict[str, List], states: Dict[str, str], now: int) -> None:
        cutoff = now - 86400
        for host, state in states.items():
            # Slow is online: only gone and back again counts as flapping.
            history.setdefault(host, []).append((now, "DOWN" if state == "DOWN" else "UP"))
        # Trim old entries across all hosts
        for host in list(history):
            history[host] = [(ts, s) for ts, s in history[host] if ts >= cutoff]
            if not history[host]:
                del history[host]

    def _flap_transitions(self, host: str, rule: AlertRule, now: int) -> int:
        """How often `host` changed in the rule's window when that is flapping, else 0.

        Confirmed outages count at rule.flap_count. Single lost pings never confirm one,
        so a connection that keeps losing them counts at twice that.
        """
        for history, needed in ((self._state_history, rule.flap_count),
                                (self._raw_history, 2 * rule.flap_count)):
            if history is self._raw_history and self._is_handheld(host):
                continue
            n = self._count_transitions(history.get(host, []), rule.flap_window_s, now)
            if n >= needed:
                return n
        return 0

    def _rebuild_flapping_hosts(self, now: int) -> None:
        """Recompute the set of hosts currently considered to be flapping."""
        flapping: set = set()
        for rule in self._rules:
            if not rule.enabled or rule.rule_type != "FLAP":
                continue
            hosts = (
                list(self._state_history.keys())
                if rule.host is None
                else [rule.host]
            )
            for host in hosts:
                if self._flap_transitions(host, rule, now):
                    flapping.add(host)
        self._flapping_hosts = flapping

    def _is_dependency_suppressed(self, host: str, states: Dict[str, str]) -> bool:
        """
        Return True if *host* is a registered child of a parent that is
        currently in the DOWN state, meaning the alert should be suppressed.
        """
        for parent_ip, children in self._dependency_map.items():
            if host in children and states.get(parent_ip) == "DOWN":
                return True
        return False

    @staticmethod
    def _count_transitions(history: list, window_s: int, now: int) -> int:
        """Count state changes within the last window_s seconds."""
        cutoff = now - window_s
        windowed = [(ts, s) for ts, s in history if ts >= cutoff]
        if len(windowed) < 2:
            return 0
        return sum(
            1 for i in range(1, len(windowed))
            if windowed[i][1] != windowed[i - 1][1]
        )
