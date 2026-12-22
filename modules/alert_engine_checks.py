"""
alert_engine_checks.py — _AlertChecksMixin: cert, service, and baseline check
evaluation.

Extracted from alert_engine.py (Sprint 2 file-budget split) to keep that file
within its 800-line budget.  AlertEngine inherits this mixin.

Provides:
  evaluate_cert_checks()      — CERT_EXPIRY / CERT_EXPIRED rule evaluation
  evaluate_service_checks()   — SERVICE_DOWN rule evaluation
  evaluate_baseline_metrics() — BASELINE_DROP rule evaluation (Sprint 3)
  evaluate_jitter_checks()    — JITTER_HIGH rule evaluation (V6 Sprint 1)
  evaluate_mesh_checks()      — MESH_DEGRADED rule evaluation (V6 Sprint 1)
  evaluate_modem_checks()     — MODEM_SIGNAL_DROP rule evaluation (V6 Sprint 1)
  evaluate_grade_check()      — GRADE_REGRESSION rule evaluation (V6 Sprint 1)
  evaluate_ip_churn_checks()  — IP_CHURN rule evaluation (V6 Sprint 1)
"""
from __future__ import annotations

import time
from typing import Dict, List, Optional, Sequence, Tuple

from modules.alert_types import (
    DEFAULT_MIN_CONSECUTIVE_BY_RULE_TYPE, AlertFired,
)
from modules.device_classifier import is_randomized_mac
from modules.tls_checker import is_local_self_signed

# GRADE_REGRESSION — worse rank = lower number
_GRADE_RANK = {"F": 0, "D": 1, "C": 2, "B": 3, "A": 4}

# MESH_DEGRADED — dBm below this is considered a weak signal
_MESH_WEAK_RSSI = -75.0
# An open weak-signal alert ends only this far above it: a node that sits on the limit
# would otherwise be reported and cleared all day.
_MESH_CLEAR_MARGIN_DB = 3.0

# SERVICE_DOWN — consecutive failed checks required before the first CRITICAL
# alert fires. Without this, a target that was never reachable (e.g. added by
# mistake, or an automated fuzz/monkey-test click landing in the add-service
# field) fires CRITICAL on its very first check and re-fires every cooldown
# forever — indistinguishable from a real outage and a source of alert
# fatigue that erodes trust in the app.
_SERVICE_DOWN_MIN_CONSECUTIVE_FAILS = (
    DEFAULT_MIN_CONSECUTIVE_BY_RULE_TYPE["SERVICE_DOWN"]
)


# Markers of a 5G-family radio mode. The ZTE reports "ENDC" (5G NSA: LTE anchor +
# NR carrier) and "NR5G"/"NR5G_SA"; other firmwares say "5G NR NSA"/"5G-NSA".
# A bare `"5G" in network_type` missed ENDC and so misread NR5G -> ENDC (5G to 5G)
# as a downgrade and ENDC -> LTE (a real one) as nothing.
_5G_MARKERS = ("5G", "NR", "ENDC", "EN-DC")


def is_5g_network_type(network_type: Optional[str]) -> bool:
    """True when the modem's reported network type is any 5G mode (SA or NSA)."""
    if not network_type:
        return False
    upper = str(network_type).upper()
    return any(m in upper for m in _5G_MARKERS)


class _AlertChecksMixin:
    """Mixin for AlertEngine providing cert, service, and baseline check evaluation methods."""

    def evaluate_service_checks(self, service_results) -> List:
        """
        Evaluate SERVICE_DOWN rules against a list of service check results.
        Accepts objects or dicts with: host, port, up, label, error.
        """
        fired: List[AlertFired] = []
        now = int(time.time())

        def _get(obj, attr):
            return obj.get(attr) if isinstance(obj, dict) else getattr(obj, attr, None)

        for rule in self._rules:
            if not rule.enabled or rule.rule_type != "SERVICE_DOWN":
                continue
            for result in service_results:
                host  = _get(result, "host") or ""
                port  = _get(result, "port") or 0
                up    = _get(result, "up")
                label = _get(result, "label") or f"{host}:{port}"
                key   = f"{host}:{port}"

                if rule.host and rule.host not in (host, key, label):
                    continue

                if up:
                    self._service_fail_streak.pop(key, None)
                    # ── S4-1: service came back — fire resolution if it was down ──
                    if key in self._service_down_since:
                        down_ts = self._service_down_since.pop(key)
                        downtime = now - down_ts
                        mins, secs = divmod(downtime, 60)
                        if mins >= 60:
                            duration = f"{mins // 60}h {mins % 60}m"
                        elif mins > 0:
                            duration = f"{mins}m {secs}s"
                        else:
                            duration = f"{secs}s"
                        resolution = self._fire_resolution(
                            rule, key, now,
                            message=f"{label} is back — was unreachable for {duration}.",
                            downtime_s=downtime,
                            cta_page="Service Heartbeat",
                            cta_filter=key,
                        )
                        if resolution:
                            fired.append(resolution)
                            if self._on_alert:
                                self._on_alert(resolution)
                    continue

                # Track downtime start on the first observed failure (used for
                # the resolution message's duration), independent of whether
                # the grace period below has elapsed yet.
                self._service_down_since.setdefault(key, now)
                streak = self._service_fail_streak.get(key, 0) + 1
                self._service_fail_streak[key] = streak
                # Phase 6: read the rule, not the module constant. Behaviour is
                # unchanged for every existing caller — AlertRule resolves an
                # unspecified min_consecutive from
                # DEFAULT_MIN_CONSECUTIVE_BY_RULE_TYPE, which carries this same
                # 3 — but a rule can now name its own grace period, and every
                # other rule type gained the same field.
                required = getattr(rule, "min_consecutive", None)
                if streak < (required or _SERVICE_DOWN_MIN_CONSECUTIVE_FAILS):
                    continue

                alert = self._fire_if_cooled(
                    rule, key, now,
                    message=(
                        f"{label} is not responding on {host} (port {port}) — "
                        f"the service may be offline or blocked by a firewall.  "
                        f"→ Restart the service  → Check firewall rules for port {port}"
                    ),
                    severity="CRITICAL",
                    value=None,
                )
                if alert:
                    fired.append(alert)
                    if self._on_alert:
                        self._on_alert(alert)

        return fired

    def evaluate_cert_checks(self, cert_results) -> List:
        """
        Evaluate CERT_EXPIRY / CERT_EXPIRED rules against a list of cert
        check objects.  Accepts any objects (or dicts) with the attributes:
          host, port, days_remaining, is_expired, error.
        """
        fired: List[AlertFired] = []
        now = int(time.time())

        def _get(obj, attr):
            return obj.get(attr) if isinstance(obj, dict) else getattr(obj, attr, None)

        for rule in self._rules:
            if not rule.enabled:
                continue
            if rule.rule_type not in ("CERT_EXPIRY", "CERT_EXPIRED"):
                continue
            for result in cert_results:
                host        = _get(result, "host") or ""
                port        = _get(result, "port") or 443
                is_expired  = _get(result, "is_expired") or False
                days        = _get(result, "days_remaining")
                error       = _get(result, "error")
                target_key  = f"{host}:{port}"

                if rule.host and rule.host not in (host, target_key):
                    continue
                if error:   # unreachable — skip cert rule evaluation
                    continue
                if is_local_self_signed(host, bool(_get(result, "is_self_signed"))):
                    continue

                if rule.rule_type == "CERT_EXPIRED" and is_expired:
                    alert = self._fire_if_cooled(
                        rule, target_key, now,
                        message=self._append_action(
                            f"Security certificate expired on {host}:{port} — "
                            f"connections may show security warnings. Renew it now.",
                            "CERT_EXPIRED",
                        ),
                        severity="CRITICAL",
                        value=float(days) if days is not None else None,
                    )
                    if alert:
                        fired.append(alert)
                        if self._on_alert:
                            self._on_alert(alert)

                elif rule.rule_type == "CERT_EXPIRY":
                    if days is not None and not is_expired and days < rule.threshold_days:
                        alert = self._fire_if_cooled(
                            rule, target_key, now,
                            message=self._append_action(
                                f"Security certificate on {host}:{port} expires in "
                                f"{days} day{'s' if days != 1 else ''} — "
                                f"renew before it expires to avoid connection warnings.",
                                "CERT_EXPIRY",
                            ),
                            severity="WARNING",
                            value=float(days),
                        )
                        if alert:
                            fired.append(alert)
                            if self._on_alert:
                                self._on_alert(alert)

        return fired

    def evaluate_baseline_metrics(
        self,
        current_mbps: float,
        prior_downloads: List[float],
        current_sinr: Optional[float] = None,
        prior_sinr: Optional[List[float]] = None,
        server_name: str = "",
        prior_servers: Optional[List[str]] = None,
    ) -> List[AlertFired]:
        """
        Evaluate BASELINE_DROP rules — delegates the actual math/copy to
        speed_drop_detector.evaluate_speed_drop() (reuse, not reimplement;
        this is the same detector the manual Speed Test page uses).

        V6 Sprint 5.2 — when the modem's SINR has also dropped below its own
        learned baseline (reuses modules.alert_baseline.modem_sinr_dropped,
        the same detector MODEM_SIGNAL_DROP uses), the message is reframed as
        a radio-link problem rather than an ISP problem, since blaming the
        ISP for a drop actually caused by weak cellular signal sends the user
        down the wrong troubleshooting path.

        Step 3d — ``prior_servers`` (same order as ``prior_downloads``) and
        ``server_name`` (this test's server) compare like with like: once that server
        has ``max(SAME_SERVER_MIN_TESTS, rule.min_samples)`` prior tests, only they are
        the baseline and the message names the server; below that, every server is.
        """
        from modules.speed_drop_detector import SAME_SERVER_MIN_TESTS, evaluate_speed_drop
        from modules.alert_baseline import modem_sinr_dropped

        fired: List[AlertFired] = []
        now = int(time.time())

        for rule in self._rules:
            if not rule.enabled or rule.rule_type != "BASELINE_DROP":
                continue
            baseline, same_server = prior_downloads, ""
            if server_name and prior_servers and len(prior_servers) == len(prior_downloads):
                mine = [d for d, s in zip(prior_downloads, prior_servers) if s == server_name]
                if len(mine) >= max(SAME_SERVER_MIN_TESTS, rule.min_samples):
                    baseline, same_server = mine, server_name
            verdict = evaluate_speed_drop(
                current_mbps,
                baseline,
                min_samples=rule.min_samples,
                server_name=same_server,
                warn_pct=rule.warn_pct,
                high_pct=rule.high_pct,
            )
            if not verdict.is_drop:
                continue
            severity = "CRITICAL" if verdict.severity == "High" else "WARNING"
            headline = verdict.headline
            if modem_sinr_dropped(current_sinr, prior_sinr or [], min_samples=rule.min_samples):
                headline = (
                    "Likely your radio signal, not your ISP: " + headline +
                    " Your modem's signal quality (SINR) has also dropped below its usual level."
                )
            alert = self._fire_if_cooled(
                rule, "speedtest", now,
                message=self._append_action(headline, "BASELINE_DROP"),
                severity=severity,
                value=verdict.drop_pct,
            )
            if alert:
                fired.append(alert)
                if self._on_alert:
                    self._on_alert(alert)

        return fired

    # ── V6 Sprint 1 — alert on data already collected ─────────────────────────

    def evaluate_jitter_checks(self, jitter_by_host: Dict[str, List[float]]) -> List[AlertFired]:
        """JITTER_HIGH — average jitter over the last ~10 min exceeds
        rule.threshold_ms.  Needs >= 3 samples to avoid firing on one spike."""
        fired: List[AlertFired] = []
        now = int(time.time())
        since = self._jitter_high_since

        for rule in self._rules:
            if not rule.enabled or rule.rule_type != "JITTER_HIGH":
                continue
            for host, samples in jitter_by_host.items():
                if rule.host and rule.host != host:
                    continue
                if len(samples) < 3:
                    continue
                avg_jitter = sum(samples) / len(samples)
                if avg_jitter > rule.threshold_ms:
                    alert = self._fire_if_cooled(
                        rule, host, now,
                        message=self._append_action(
                            f"{host} has unstable jitter ({avg_jitter:.0f} ms average, normally under "
                            f"{rule.threshold_ms:.0f} ms) — this can cause choppy calls and stutter.",
                            "JITTER_HIGH",
                        ),
                        severity="WARNING",
                        value=avg_jitter,
                    )
                    if alert:
                        since.setdefault(host, now)
                        fired.append(alert)
                        if self._on_alert:
                            self._on_alert(alert)
                elif host in since:
                    since.pop(host)
                    resolution = self._fire_resolution(
                        rule, host, now,
                        message=f"{host}'s jitter is back to normal ({avg_jitter:.0f} ms).",
                        cta_page="Network Logger",
                        cta_filter=host,
                    )
                    if resolution:
                        fired.append(resolution)
                        if self._on_alert:
                            self._on_alert(resolution)

        return fired

    def evaluate_mesh_checks(
        self,
        unit_count: int,
        online_count: int,
        worst_unit: Optional[str] = None,
        worst_rssi: Optional[float] = None,
        offline: Sequence[Tuple[str, str]] = (),
    ) -> List[AlertFired]:
        """MESH_DEGRADED — a mesh node dropped offline, or the weakest node's
        RSSI is below _MESH_WEAK_RSSI, for rule.min_consecutive polls in a row.

        offline — (name, ip) of the nodes that are off, where the mesh reports them.
        """
        fired: List[AlertFired] = []
        now = int(time.time())
        key = "mesh"

        for rule in self._rules:
            if not rule.enabled or rule.rule_type != "MESH_DEGRADED":
                continue
            was_degraded = key in self._mesh_degraded_since
            limit = _MESH_WEAK_RSSI + (_MESH_CLEAR_MARGIN_DB if was_degraded else 0.0)
            node_off = online_count < unit_count
            bad = node_off or (worst_rssi is not None and worst_rssi < limit)
            self._mesh_bad_streak = self._mesh_bad_streak + 1 if bad else 0
            degraded = bad and (was_degraded or self._mesh_bad_streak >= rule.min_consecutive)
            if bad and not degraded:
                continue
            off_ips = {ip for _name, ip in offline if ip}
            if (degraded and node_off and not was_degraded and off_ips
                    and len(off_ips) == unit_count - online_count
                    and all(ip in self._host_down_since for ip in off_ips)):
                continue   # Host Down already reported exactly these nodes

            if degraded:
                if node_off:
                    detail = f"{unit_count - online_count} of {unit_count} mesh node(s) offline"
                    names = [n for n, _ip in offline if n]
                    if names:
                        detail += f": {', '.join(names[:4])}"
                else:
                    detail = f"weakest node ({worst_unit or 'unknown'}) has a poor signal ({worst_rssi:.0f} dBm)"
                alert = self._fire_if_cooled(
                    rule, key, now,
                    message=self._append_action(
                        f"Your mesh network is degraded — {detail}.",
                        "MESH_DEGRADED",
                    ),
                    severity="WARNING",
                    value=worst_rssi,
                )
                if alert:
                    self._mesh_degraded_since.setdefault(key, now)
                    self._mesh_offline_hosts = off_ips
                    fired.append(alert)
                    if self._on_alert:
                        self._on_alert(alert)
            elif was_degraded:
                self._mesh_degraded_since.pop(key, None)
                self._mesh_offline_hosts = set()
                resolution = self._fire_resolution(
                    rule, key, now,
                    message="Your mesh network is back to full health.",
                    cta_page="Hardware",
                    cta_filter=None,
                )
                if resolution:
                    fired.append(resolution)
                    if self._on_alert:
                        self._on_alert(resolution)

        return fired

    def evaluate_modem_checks(
        self,
        network_type: Optional[str],
        current_sinr: Optional[float],
        prior_sinr: List[float],
        prior_network_type: Optional[str],
    ) -> List[AlertFired]:
        """MODEM_SIGNAL_DROP — fires on a 5G->LTE band downgrade, or when
        current SINR drops more than 2 std-devs below the learned baseline
        (reuses modules.alert_baseline.modem_sinr_dropped)."""
        from modules.alert_baseline import modem_sinr_dropped

        fired: List[AlertFired] = []
        now = int(time.time())
        key = "modem"

        for rule in self._rules:
            if not rule.enabled or rule.rule_type != "MODEM_SIGNAL_DROP":
                continue

            # A downgrade is a *condition* (off 5G since it was last on 5G), not
            # the single poll where the type changed — otherwise it "resolved" on
            # the next poll and every band hop was an alert + resolution pair.
            if self._modem_had_5g is None and is_5g_network_type(prior_network_type):
                self._modem_had_5g = True
            if is_5g_network_type(network_type):
                self._modem_had_5g = True
            downgraded = bool(
                self._modem_had_5g and network_type
                and not is_5g_network_type(network_type)
            )
            dropped = modem_sinr_dropped(current_sinr, prior_sinr, min_samples=rule.min_samples)
            # Sustained only — one bad 30 s poll is radio noise, not news.
            self._modem_bad_streak = self._modem_bad_streak + 1 if (downgraded or dropped) else 0
            degraded = self._modem_bad_streak >= rule.min_consecutive
            if (downgraded or dropped) and not degraded:
                continue

            if degraded:
                if downgraded:
                    message = (
                        f"Your modem downgraded from 5G to {network_type} — "
                        f"speeds and latency may suffer."
                    )
                else:
                    message = (
                        f"Your modem's signal quality dropped well below its usual level "
                        f"(SINR {current_sinr:.1f} dB) — check antenna placement or position."
                    )
                alert = self._fire_if_cooled(
                    rule, key, now,
                    message=self._append_action(message, "MODEM_SIGNAL_DROP"),
                    severity="WARNING",
                    value=current_sinr,
                )
                if alert:
                    self._modem_degraded_since.setdefault(key, now)
                    fired.append(alert)
                    if self._on_alert:
                        self._on_alert(alert)
            elif key in self._modem_degraded_since:
                self._modem_degraded_since.pop(key, None)
                resolution = self._fire_resolution(
                    rule, key, now,
                    message="Your modem's signal is back to normal.",
                    cta_page="Hardware",
                    cta_filter=None,
                )
                if resolution:
                    fired.append(resolution)
                    if self._on_alert:
                        self._on_alert(resolution)

        return fired

    def evaluate_grade_check(
        self,
        grade: str,
        score: float,
        verdict: str,
        prior_grade: Optional[str],
    ) -> List[AlertFired]:
        """GRADE_REGRESSION — the network health grade declined vs. the
        previous run (e.g. A -> C).  Severity scales with how many ranks it fell."""
        fired: List[AlertFired] = []
        now = int(time.time())
        key = "network-grade"

        if prior_grade is None:
            return fired

        new_rank = _GRADE_RANK.get(grade.upper())
        old_rank = _GRADE_RANK.get(prior_grade.upper())
        if new_rank is None or old_rank is None or new_rank >= old_rank:
            return fired

        drop = old_rank - new_rank

        for rule in self._rules:
            if not rule.enabled or rule.rule_type != "GRADE_REGRESSION":
                continue
            alert = self._fire_if_cooled(
                rule, key, now,
                message=self._append_action(
                    f"Your network health grade dropped from {prior_grade} to {grade} "
                    f"({verdict}).",
                    "GRADE_REGRESSION",
                ),
                severity="CRITICAL" if drop >= 2 else "WARNING",
                value=score,
            )
            if alert:
                fired.append(alert)
                if self._on_alert:
                    self._on_alert(alert)

        return fired

    def evaluate_ip_churn_checks(self, churn_counts: Dict[str, int]) -> List[AlertFired]:
        """IP_CHURN — a device has used 3+ distinct IPs within 24 h, usually
        because it has no DHCP reservation.  `churn_counts` is
        {mac: distinct_ip_count}, pre-filtered by the caller's query."""
        fired: List[AlertFired] = []
        now = int(time.time())
        since = self._ip_churn_since

        for rule in self._rules:
            if not rule.enabled or rule.rule_type != "IP_CHURN":
                continue

            for mac, count in churn_counts.items():
                if rule.host and rule.host != mac:
                    continue
                if is_randomized_mac(mac):
                    # S4: a locally-administered/privacy-randomised MAC
                    # churning IPs is normal phone/OS behaviour (the OS
                    # itself rotates the address), not a missing DHCP
                    # reservation -- skip rather than alert on noise.
                    continue
                alert = self._fire_if_cooled(
                    rule, mac, now,
                    message=self._append_action(
                        f"Device {mac} has used {count} different IP addresses in the last "
                        f"24 hours — it may be missing a DHCP reservation.",
                        "IP_CHURN",
                    ),
                    severity="WARNING",
                    value=float(count),
                )
                if alert:
                    since.setdefault(mac, now)
                    fired.append(alert)
                    if self._on_alert:
                        self._on_alert(alert)

            recovered = [mac for mac in list(since) if mac not in churn_counts]
            for mac in recovered:
                since.pop(mac)
                resolution = self._fire_resolution(
                    rule, mac, now,
                    message=f"Device {mac}'s IP address is stable again.",
                    cta_page="Devices",
                    cta_filter=mac,
                )
                if resolution:
                    fired.append(resolution)
                    if self._on_alert:
                        self._on_alert(resolution)

        return fired
