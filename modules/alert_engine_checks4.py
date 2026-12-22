"""
alert_engine_checks4.py — _AlertChecksMixin4: ARP_SPOOF / ROGUE_DHCP /
CONFIG_DRIFT rule evaluation (V6 Sprint 4 — "passive always-on guards").

New file rather than growing alert_engine_checks3.py further — keeps every
alert_engine_checks*.py file under the RULE-AH1 780-line budget (see
tests/test_module_loc.py).

Provides:
  evaluate_arp_watch_checks()   — ARP_SPOOF / ARP_IDENTITY_CHANGE: each
                                   SpoofEvent from an ArpWatchReport is
                                   triaged by modules.arp_identity_triage
                                   (harmless owner change vs MITM) before
                                   it can alert.
  evaluate_dhcp_watch_checks()  — ROGUE_DHCP: one alert per rogue DHCPOffer
                                   from modules.dhcp_watch.DhcpWatchReport.
  evaluate_config_drift_checks() — CONFIG_DRIFT: one alert per added/removed
                                   device or role (device_type) change found
                                   in a modules.config_baseline.SnapshotDiff
                                   between the latest scheduled-discovery
                                   snapshot and the user-blessed baseline.

None of these three fire a resolution alert — same reasoning as
NEW_OPEN_PORT/NEW_CVE/NEW_EXPOSURE in alert_engine_checks3.py: the event
itself is the notable moment, there is no persistent "still spoofing" state
to track a recovery from.
"""
from __future__ import annotations

import json
import logging
import time
from typing import TYPE_CHECKING, Callable, List, Optional

from modules.alert_types import INCIDENT_REMINDER_SECONDS, AlertFired

if TYPE_CHECKING:
    from modules.arp_identity_triage import TriageContext

_log = logging.getLogger(__name__)


def _most_serious_first(event) -> tuple:
    """Order of one capture window's events: the first one tells the user about the attack."""
    kinds = ("GATEWAY_HIJACK", "IP_TAKEOVER", "DUAL_CLAIM", "MAC_CLONE")
    return (event.assessment.severity != "CRITICAL",
            kinds.index(event.event_type) if event.event_type in kinds else len(kinds))


class _AlertChecksMixin4:
    """Mixin for AlertEngine providing ARP_SPOOF/ROGUE_DHCP/CONFIG_DRIFT checks."""

    def set_arp_identity_context(
        self, factory: Optional[Callable[[], "TriageContext"]],
    ) -> None:
        """Inject the history ARP identity triage reads (app.py builds it from
        MetricStore + the saved identity-change marks). Called once per batch so
        each capture window sees one inventory snapshot. None = no history: only
        the MITM vetoes apply, and every other takeover alerts as before."""
        self._arp_identity_ctx_factory = factory

    def evaluate_arp_watch_checks(self, report) -> List[AlertFired]:
        """ARP_SPOOF / ARP_IDENTITY_CHANGE — one ARP watch window's events.

        Every event is triaged first (and ``event.assessment`` set) whether or
        not a rule is enabled, so ARP Spoof Watch can colour its rows. Then:
          MITM_SUSPECTED / UNCERTAIN → ARP_SPOOF at the triage severity
          IDENTITY_CHANGE_LIKELY     → ARP_IDENTITY_CHANGE (Insight, Info)
          ADDRESS_REASSIGNED, a user-marked pair, GRAT_FLOOD → no alert

        One attack is several events (takeover, both MACs answering, one MAC on two
        addresses), so ARP_SPOOF is told once per victim and intruder, by the most serious.
        """
        from modules.arp_identity_triage import assess_events, victim_of

        fired: List[AlertFired] = []
        now = int(time.time())
        factory = getattr(self, "_arp_identity_ctx_factory", None)
        try:
            ctx = factory() if factory else None
        except Exception:
            _log.warning("ARP identity history unavailable; triaging without it", exc_info=True)
            ctx = None
        assess_events(report.events, ctx)

        for rule in self._rules:
            if not rule.enabled or rule.rule_type not in ("ARP_SPOOF", "ARP_IDENTITY_CHANGE"):
                continue
            for evt in sorted(report.events, key=_most_serious_first):
                if evt.event_type == "GRAT_FLOOD":
                    continue  # flood detection is noisy — takeover/hijack/clone only
                a = evt.assessment
                if a.suppressed or a.classification == "ADDRESS_REASSIGNED":
                    continue  # logged by assess_events(); the table row is enough
                target = ("ARP_IDENTITY_CHANGE" if a.classification == "IDENTITY_CHANGE_LIKELY"
                          else "ARP_SPOOF")
                if rule.rule_type != target:
                    continue
                host = victim_of(evt, ctx)
                if rule.host and rule.host != host:
                    continue
                if target == "ARP_SPOOF":
                    attack = f"{host}::{(evt.attacker_mac or '').lower()}"
                    key = f"{attack}::{a.severity}"
                    told = self._last_fired.get(f"{rule.name}::{attack}::CRITICAL", 0)
                    if a.severity != "CRITICAL" and now - told < INCIDENT_REMINDER_SECONDS:
                        continue      # the attack was already told as Critical
                else:
                    key = f"{host}::{evt.event_type}::{evt.attacker_mac}"
                text = a.summary if target == "ARP_IDENTITY_CHANGE" else evt.verdict
                alert = self._fire_if_cooled(
                    rule, key, now,
                    message=self._append_action(text, target),
                    severity=a.severity,
                    value=None,
                )
                if alert:
                    alert.host = host
                    alert.cta_filter = host
                    alert.confidence = a.confidence
                    alert.evidence_json = json.dumps({
                        "classification": a.classification, "reasons": a.reasons,
                        "new_mac": evt.attacker_mac, "old_mac": evt.original_mac,
                    })
                    fired.append(alert)
                    if self._on_alert:
                        self._on_alert(alert)

        return fired

    def evaluate_dhcp_watch_checks(self, report) -> List[AlertFired]:
        """ROGUE_DHCP — a background DHCP watch cycle saw an offer from an
        unexpected server."""
        fired: List[AlertFired] = []
        now = int(time.time())

        for rule in self._rules:
            if not rule.enabled or rule.rule_type != "ROGUE_DHCP":
                continue
            for offer in report.rogue_offers:
                host = offer.server_ip
                if rule.host and rule.host != host:
                    continue
                alert = self._fire_if_cooled(
                    rule, f"{host}::{offer.server_mac}", now,
                    message=self._append_action(offer.verdict, "ROGUE_DHCP"),
                    severity="CRITICAL",
                    value=None,
                )
                if alert:
                    alert.host = host
                    alert.cta_filter = host
                    fired.append(alert)
                    if self._on_alert:
                        self._on_alert(alert)

        return fired

    def evaluate_config_drift_checks(self, diff) -> List[AlertFired]:
        """CONFIG_DRIFT — a device was added/removed, or a device's role
        (device_type) changed, versus the user-blessed baseline snapshot."""
        fired: List[AlertFired] = []
        now = int(time.time())

        for rule in self._rules:
            if not rule.enabled or rule.rule_type != "CONFIG_DRIFT":
                continue

            for ip in diff.added_devices:
                if rule.host and rule.host != ip:
                    continue
                alert = self._fire_if_cooled(
                    rule, f"{ip}::added", now,
                    message=self._append_action(
                        f"{ip} is not in your blessed baseline — this device joined "
                        "the network since the last approved snapshot.",
                        "CONFIG_DRIFT",
                    ),
                    severity="WARNING",
                    value=None,
                )
                if alert:
                    alert.host = ip
                    alert.cta_filter = ip
                    fired.append(alert)
                    if self._on_alert:
                        self._on_alert(alert)

            for ip in diff.removed_devices:
                if rule.host and rule.host != ip:
                    continue
                alert = self._fire_if_cooled(
                    rule, f"{ip}::removed", now,
                    message=self._append_action(
                        f"{ip} was in your blessed baseline but is no longer on the "
                        "network.",
                        "CONFIG_DRIFT",
                    ),
                    severity="WARNING",
                    value=None,
                )
                if alert:
                    alert.host = ip
                    alert.cta_filter = ip
                    fired.append(alert)
                    if self._on_alert:
                        self._on_alert(alert)

            for ip, fields in diff.changed_fields.items():
                role_change = fields.get("device_type")
                if not role_change:
                    continue
                if rule.host and rule.host != ip:
                    continue
                alert = self._fire_if_cooled(
                    rule, f"{ip}::role", now,
                    message=self._append_action(
                        f"{ip}'s role changed from {role_change.get('old') or 'unknown'} "
                        f"to {role_change.get('new') or 'unknown'} versus your blessed "
                        "baseline.",
                        "CONFIG_DRIFT",
                    ),
                    severity="WARNING",
                    value=None,
                )
                if alert:
                    alert.host = ip
                    alert.cta_filter = ip
                    fired.append(alert)
                    if self._on_alert:
                        self._on_alert(alert)

        return fired
