"""
scan_persistence.py — module-layer boundary for scan/background-driven writes
(ARCH RULE 1, item #21).

The Dashboard scan-glue mixins (scan_wiring, scan_enrichment, tabs, tabs_analysis,
dashboard) produce metrics during a scan and must not write MetricStore directly —
direct UI writes are how the device_ip_history double-count bug happened. These
thin pass-throughs keep the write surface in the module layer.

persist_alert() is the one non-trivial helper: it collapses the six identical
`record_alert_fired(a.rule_name, a.host, a.severity, a.message, ts=a.ts,
rule_type=a.rule_type)` call sites into a single object-taking function.

Pure module: no PyQt import, no direct DB writes. Callers import by name:

    from modules.scan_persistence import record_rtt, persist_alert
    record_rtt(store, ip, rtt_ms)
    persist_alert(store, alert)

Invariant: record_ip_observation is deliberately NOT wrapped — its single-writer
rule (DeviceTracker.process_scan) must remain the only path (see metric_store.py).
"""
from __future__ import annotations

import logging
from typing import Any, Callable

log = logging.getLogger(__name__)


def _sample(write: Callable, *args: Any) -> None:
    """Store a reading that a timer of the window delivers. With a full disk it is lost: an error
    there closes the app, and the next reading comes by itself."""
    try:
        write(*args)
    except Exception as exc:
        log.warning("A reading was not stored: %s", exc)


def record_rtt(store: Any, host: str, rtt_ms: float, **kwargs: Any) -> None:
    """Persist a round-trip-time sample (wraps MetricStore.record_rtt)."""
    store.record_rtt(host, rtt_ms, **kwargs)


def persist_alert(store: Any, alert: Any) -> int:
    """Persist a fired alert object (wraps MetricStore.record_alert_fired).

    **The single choke point for writing an alert.** Unpacks the whole
    AlertFired dataclass so callers pass the object rather than repeating its
    fields — and so a field added to the dataclass reaches history everywhere
    at once. Schema v22 widened the row from 6 of 12 fields to all of them;
    before that, `app.py` also carried eight hand-written
    `store.record_alert_fired(...)` calls, so any widening would have landed on
    some alerts and not others.

    Returns the new alert row id.
    """
    return store.record_alert_fired(
        alert.rule_name, alert.host, alert.severity, alert.message,
        ts=alert.ts, rule_type=alert.rule_type,
        value=getattr(alert, "value", None),
        confidence=getattr(alert, "confidence", None),
        evidence_json=getattr(alert, "evidence_json", None),
        is_resolution=bool(getattr(alert, "is_resolution", False)),
    )


def record_mesh_snapshot(store: Any, **kwargs: Any) -> None:
    """Persist a mesh signal snapshot (wraps MetricStore.record_mesh_snapshot)."""
    store.record_mesh_snapshot(**kwargs)


def record_modem_signal(store: Any, **kwargs: Any) -> None:
    """Persist a modem signal snapshot (wraps MetricStore.record_modem_signal)."""
    store.record_modem_signal(**kwargs)


def record_plugin_snapshot(store: Any, plugin_name: str, data: dict) -> None:
    """Persist a hardware-plugin snapshot (wraps MetricStore.record_plugin_snapshot)."""
    _sample(store.record_plugin_snapshot, plugin_name, data)


def record_app_traffic_sample(store: Any, **kwargs: Any) -> None:
    """Persist an app-traffic sample (wraps MetricStore.record_app_traffic_sample)."""
    store.record_app_traffic_sample(**kwargs)


def record_app_traffic_samples(store: Any, samples: list) -> None:
    """Persist a batch of app-traffic samples in one transaction
    (wraps MetricStore.record_app_traffic_samples, Phase B1)."""
    _sample(store.record_app_traffic_samples, samples)


def record_grade(store: Any, grade: str, score: float, verdict: str) -> None:
    """Persist an overall network grade (wraps MetricStore.record_grade)."""
    store.record_grade(grade, score, verdict)


def upsert_known_device(store: Any, mac: str, **kwargs: Any) -> None:
    """Insert/update a known_device row from a scan (wraps upsert_known_device)."""
    store.upsert_known_device(mac, **kwargs)


def record_speed_test(store: Any, **kwargs: Any) -> None:
    """Persist a speed-test result (wraps MetricStore.record_speed_test)."""
    store.record_speed_test(**kwargs)


def close_ended_network_outage(store) -> bool:
    """Close a group outage in the history that was over before the app was last closed.

    v2.8.0 announced a group outage and never its end, so the first start of a newer
    version told the user "your network is answering again after 6 h", hours late and with
    the wrong duration. Over = in the newest check of each home device after the alert,
    more than half answered: the same rule AlertEngine closes a group by. An outage that
    was still on when the app closed stays open. Returns True when a row was closed.
    """
    from modules.alert_engine_cycle import _is_internet_host
    from modules.alert_types import NETWORK_KEY
    from modules.metric_store_schema import REACHABLE_STATES

    closed = False
    for row in store.get_open_incidents(["HOST_DOWN"]):
        if row["dedup_key"].split("::", 1)[-1] != NETWORK_KEY:
            continue
        home = [v for ip, v in store.last_states_since(row["ts"]).items()
                if not _is_internet_host(ip)]
        answered = [ts for state, ts in home if state in REACHABLE_STATES]
        if home and 2 * len(answered) > len(home):
            store.mark_alert_resolved(row["dedup_key"], max(answered))
            closed = True
    return closed
