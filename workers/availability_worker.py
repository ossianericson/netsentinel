"""
AvailabilityWorker — QThread wrapper for the background availability monitor.

Creates one long-running thread that:
  1. Waits interval_s seconds between cycles (interruptible via stop()).
  2. Calls AvailabilityMonitor.run_cycle() and emits signals for the UI.

Signals
-------
cycle_done(dict)        — emitted after every cycle: {"ts": int, "states": {}, "rtts": {},
                          "evidence": [...], "off_network": bool, "rechecked": [...],
                          "internet": bool, "router": str, "router_answers": bool | None}
                          (availability_monitor.cycle_payload)
state_changed(str, str, str)  — host, previous_state, current_state
error(str)              — human-readable error message

Usage (in app.py / dashboard.py)
---------------------------------
    worker = AvailabilityWorker(store=metric_store)
    worker.state_changed.connect(my_slot)
    worker.start()
    ...
    worker.stop()
    worker.wait()
"""

import time
from typing import List, Optional

from PyQt6.QtCore import QThread, pyqtSignal

from modules.availability_monitor import (
    AvailabilityMonitor, CycleResult, TargetConfig, cycle_payload,
)
from modules.metric_store import MetricStore
from modules.utils_net import on_same_network_as


class AvailabilityWorker(QThread):
    """Background QThread that runs the availability monitor on a fixed interval."""

    # Emitted after every completed cycle
    cycle_done    = pyqtSignal(dict)
    # Emitted for each state transition within a cycle
    state_changed = pyqtSignal(str, str, str)   # host, previous, current
    # Emitted on unexpected errors
    error         = pyqtSignal(str)

    def __init__(
        self,
        store: MetricStore,
        targets: Optional[List[TargetConfig]] = None,
        interval_s: int = 60,
        parent=None,
        threshold_provider=None,
        confirm_down: bool = False,
        jitter_hosts=None,
        evidence_fn=None,
        lan_check=on_same_network_as,
        router_fn=None,
        always_fn=None,
        router=None,
    ):
        """evidence_fn: Probe Targets audit B2 (see AvailabilityMonitor); app.py passes
        probe_reachability.internet_evidence when experimental/probe_reachability_hint
        is on.

        router_fn: see AvailabilityMonitor; app.py passes probe_reachability.router_answers
        for the internet test addresses.

        lan_check: see AvailabilityMonitor. Time this PC spends off the devices'
        network is not stored as their downtime.

        always_fn, router: see AvailabilityMonitor; ui/scan_wiring.py passes the watched
        devices and the router.

        threshold_provider / confirm_down are the Signal Quality Phase 3b
        options, passed straight through to AvailabilityMonitor. Both default to
        the pre-Phase-3 behaviour; app.py supplies them unless
        `experimental/signal_quality_v2` is off (on by default since v2.9.0)."""
        super().__init__(parent)
        self._stop_requested = False
        self._monitor = AvailabilityMonitor(
            store=store,
            targets=targets,
            interval_s=interval_s,
            threshold_provider=threshold_provider,
            confirm_down=confirm_down,
            jitter_hosts=jitter_hosts,
            evidence_fn=evidence_fn,
            lan_check=lan_check,
            router_fn=router_fn,
            always_fn=always_fn,
            router=router,
        )

    # ── Public API ────────────────────────────────────────────────────────────

    def set_targets(self, targets: List[TargetConfig]) -> None:
        """Update targets; takes effect on the next cycle."""
        self._monitor.set_targets(targets)

    def rename_targets(self, targets: List[TargetConfig]) -> None:
        self._monitor.rename_targets(targets)

    def set_network(self, router_mac) -> None:
        """Another router: see AvailabilityMonitor.set_network()."""
        self._monitor.set_network(router_mac)

    def set_jitter_hosts(self, hosts) -> None:
        """Update the jitter nomination; takes effect on the next cycle.

        Paired with set_targets() on the rescan path: the gateway is only known
        once network info has resolved, which can be after this worker was
        built. See AvailabilityMonitor.set_jitter_hosts().
        """
        self._monitor.set_jitter_hosts(hosts)

    def stop(self) -> None:
        """Request graceful shutdown. Call wait() afterwards to join."""
        self._stop_requested = True

    # ── QThread entry point ───────────────────────────────────────────────────

    def run(self) -> None:
        interval = self._monitor.interval_s
        while not self._stop_requested:
            try:
                result: CycleResult = self._monitor.run_cycle()
                self.cycle_done.emit(cycle_payload(result))
                # F5: fetch the known-device map once per cycle rather than
                # once per state change (only needed at all when something
                # transitioned this cycle).
                _known = None
                if result.changes:
                    try:
                        _known = self._monitor._store.get_known_devices()
                    except Exception:
                        pass  # non-fatal — audit trail is best-effort
                for change in result.changes:
                    self.state_changed.emit(
                        change.host,
                        change.previous or "",
                        change.current,
                    )
                    # Record availability transitions in device audit trail
                    if _known is None:
                        continue
                    try:
                        from modules.device_tracker import record_event as _rec_ev
                        _mac = next(
                            (kd.mac for kd in _known.values()
                             if kd.ip == change.host),
                            None,
                        )
                        if _mac:
                            if change.current in ("DOWN", "DEGRADED"):
                                _rec_ev(_mac, "went_offline",
                                        change.previous or "", change.current,
                                        "availability", self._monitor._store)
                            elif change.current in ("UP", "RECOVERED"):
                                _rec_ev(_mac, "came_online",
                                        change.previous or "", change.current,
                                        "availability", self._monitor._store)
                    except Exception:
                        pass  # non-fatal — audit trail is best-effort
            except Exception as exc:  # noqa: BLE001
                self.error.emit(str(exc))

            # Interruptible sleep — check stop flag every second
            for _ in range(interval):
                if self._stop_requested:
                    return
                time.sleep(1)
