"""Orchestrates all detection modules for one-click 'What's Wrong?' diagnosis."""

from __future__ import annotations

import logging
import threading
from typing import Optional

from PyQt6.QtCore import QThread, pyqtSignal

from modules.ipv6_health import IPV6_CATEGORIES as _IPV6_STEP_CATEGORIES
from modules.layer_watch import WATCH_CATEGORIES as _WATCH_STEP_CATEGORIES
from modules.path_mtu import MTU_CATEGORIES as _MTU_STEP_CATEGORIES
from modules.utils import get_offenders_path
from workers.probe_check_worker import probe_reachability_hint_on

log = logging.getLogger(__name__)


_DIAG_STEP_CATEGORIES = frozenset({
    "DNS Resolution Failure", "DNS Leak Detected", "Very Low Download Speed",
    "Local Network / Router Unreachable", "External ISP Issue",
    "Chronic Connectivity Loss", "High Jitter — Unstable Latency",
})
_STORM_STEP_CATEGORIES = frozenset({
    "Broadcast Storm", "Degraded IoT Device — Excessive Broadcasting",
    "High Jitter — Unstable Latency",
})
_STP_STEP_CATEGORIES = frozenset({
    "Rogue Network Bridge",
})

# Connection watch (modules/layer_watch.py) — "My connection keeps dropping".
# Long enough to catch a fault that recurs every 30–65 s; a "Verify this fix"
# re-check uses the shorter window.
WATCH_SECONDS = 120.0
VERIFY_WATCH_SECONDS = 60.0
# "My internet is slow" watches too: on the reference line speed tests stalled
# under load while ping looked fine — slow is often "keeps stalling".
SLOW_WATCH_SECONDS = 60.0


class DiagnosisWorker(QThread):
    """Runs all detection modules sequentially, skipping any that fail."""

    progress = pyqtSignal(int, str)  # (0–100, step label)
    finished = pyqtSignal(object)    # CorrelationResult | None (None = cancelled/error)
    watch_round = pyqtSignal(object) # layer_watch.WatchUpdate — one per connection-watch round

    def __init__(
        self,
        gateway_ip: Optional[str] = None,
        gateway_mac: Optional[str] = None,
        symptom: str = "",
        focused_on: Optional[str] = None,
        store=None,
        parent=None,
        modem_host: Optional[str] = None,
        watch_seconds: Optional[float] = None,
        load_test: bool = False,
    ):
        super().__init__(parent)
        self._gateway_ip  = gateway_ip
        self._gateway_mac = gateway_mac
        self._symptom     = symptom      # "slow" | "dropping" | "noconn" | ""
        self._focused_on  = focused_on   # category name → run only relevant steps
        self._store       = store        # MetricStore — optional, for recent_alerts (V6 5.1)
        self._modem_host  = modem_host   # configured modem address, if any (connection watch)
        self._watch_seconds = watch_seconds
        self._load_test   = load_test    # optional download burst during the watch
        # Probe Targets audit B2 flag, read here on the GUI thread.
        self._reachability_hint = probe_reachability_hint_on()
        self._stop        = threading.Event()
        # Ends only the connection watch; the diagnosis still completes.
        self._watch_stop  = threading.Event()

    def stop(self) -> None:
        self._stop.set()
        self._watch_stop.set()

    def finish_watch_early(self) -> None:
        """"Stop watching — show results": end the watch, keep what it saw."""
        self._watch_stop.set()

    @staticmethod
    def _load_fn():
        """The capped download burst the watch runs for the optional load test."""
        from modules import load_burst

        def _burst(stop_event, seconds: float):
            return load_burst.run_burst(seconds, stop_event=stop_event)
        return _burst

    def _attach_modem_samples(self, watch_result, duration: float) -> None:
        """Stored modem readings from around the watch, for per-drop context."""
        if self._store is None:
            return
        try:
            from modules.modem_context import MAX_GAP_S
            hours = (duration + 2 * MAX_GAP_S) / 3600.0
            watch_result.modem_samples = list(
                self._store.query_modem_signal_log(hours=hours, limit=100))
        except Exception:
            # Context only — the watch result stands without modem readings.
            log.debug("diagnosis: modem readings unavailable", exc_info=True)

    def run(self) -> None:
        # Thin wrapper: the body guards each diagnostic step individually, but the
        # progress/finished emits between steps are unguarded, and an escape from
        # run() is routed through sys.excepthook on this worker thread. finished
        # already carries None for "cancelled or error", so consumers need no change.
        try:
            self._run_body()
        except Exception:
            log.exception("Diagnosis worker failed")
            self.finished.emit(None)

    def _run_body(self) -> None:
        from modules.root_cause_correlator import correlate

        # Focused mode: only run steps relevant to the named finding category.
        # Used by the "Verify this fix" button to do a fast re-check.
        if self._focused_on:
            _run_diag  = self._focused_on in _DIAG_STEP_CATEGORIES
            _run_storm = self._focused_on in _STORM_STEP_CATEGORIES
            _run_stp   = self._focused_on in _STP_STEP_CATEGORIES
            _run_watch = self._focused_on in _WATCH_STEP_CATEGORIES
            _run_ipv6  = self._focused_on in _IPV6_STEP_CATEGORIES
            _run_mtu   = self._focused_on in _MTU_STEP_CATEGORIES
        else:
            # Symptom routing: skip steps that can't explain the reported symptom.
            # "noconn" → gateway/DNS are the priority; storm/STP are secondary noise.
            # "slow"   → diagnostics + storm matter; STP loops are less likely.
            # "dropping" → all steps relevant; STP/storm are primary suspects.
            # ""       → run everything (default / command-palette entry).
            _run_diag  = True
            _run_storm = self._symptom in ("dropping", "slow", "")
            _run_stp   = self._symptom in ("dropping", "")
            # Intermittent drops and stalls need watching over time, not one snapshot.
            _run_watch = self._symptom in ("dropping", "slow")
            # Half-working IPv6 delays every new connection — cheap (~2 s), always worth it.
            _run_ipv6  = True
            # A small path MTU explains pages that half-load; useless with no connection.
            _run_mtu   = self._symptom != "noconn"

        diag_result: object          = None
        storm_result: object         = None
        stp_bpdus: list              = []
        fingerprint_devices: list    = []
        watch_result: object         = None
        ipv6_result: object          = None
        mtu_result: object           = None
        not_checked: list            = []       # attempted, and this PC cannot listen
        loops_listened               = False

        # ── Step 1: Network diagnostics (~15 s) ───────────────────────────────
        if _run_diag:
            self.progress.emit(5, "Checking your router…")
            try:
                from modules import network_diagnostics
                diag_result = network_diagnostics.scan(
                    gateway_ip=self._gateway_ip,
                    progress_cb=lambda msg: self.progress.emit(20, msg),
                    stop_event=self._stop,
                )
            except Exception:
                log.exception("diagnosis: network_diagnostics failed, skipping")
            if self._stop.is_set():
                self.finished.emit(None)
                return

        # ── Step 1b: Connection watch (~2 min) — "keeps dropping" only ───────
        if _run_watch:
            duration = self._watch_seconds or (
                VERIFY_WATCH_SECONDS if self._focused_on
                else SLOW_WATCH_SECONDS if self._symptom == "slow" else WATCH_SECONDS)
            self.progress.emit(25, "Watching your connection…")

            def _on_watch(elapsed: float, total: float, drops: int) -> None:
                left = max(int(round(total - elapsed)), 0)
                pct = 25 + int(25 * min(elapsed / total, 1.0)) if total else 50
                caught = ("no drops so far" if drops == 0 else
                          f"{drops} drop{'s' if drops != 1 else ''} caught so far")
                self.progress.emit(
                    pct, f"Watching your connection — {left // 60}:{left % 60:02d} left · {caught}")

            try:
                from modules.layer_watch import run_watch
                from modules.layer_watch_findings import format_timeline
                watch_result = run_watch(
                    gateway_ip=self._gateway_ip or getattr(diag_result, "gateway_ip", None),
                    modem_host=self._modem_host,
                    duration_s=duration,
                    stop_event=self._watch_stop,
                    progress_cb=_on_watch,
                    round_cb=self.watch_round.emit,
                    load_fn=self._load_fn() if self._load_test else None,
                    reachability_hint=self._reachability_hint,
                )
                self._attach_modem_samples(watch_result, duration)
                log.info("diagnosis: %s", format_timeline(watch_result))
            except Exception:
                log.exception("diagnosis: connection watch failed, skipping")
            if self._stop.is_set():
                self.finished.emit(None)
                return

        # ── Step 1c: IPv6 check (~2 s) ────────────────────────────────────────
        if _run_ipv6:
            self.progress.emit(52, "Checking IPv6…")
            try:
                from modules import ipv6_health
                ipv6_result = ipv6_health.check()
            except Exception:
                log.exception("diagnosis: IPv6 check failed, skipping")
            if self._stop.is_set():
                self.finished.emit(None)
                return

        # ── Step 1d: Path MTU (~1–20 s) — skipped for "noconn" ──────────────
        if _run_mtu:
            self.progress.emit(53, "Measuring the largest packet your connection carries…")
            try:
                from modules import path_mtu
                mtu_result = path_mtu.find_path_mtu()
            except Exception:
                log.exception("diagnosis: path MTU test failed, skipping")
            if self._stop.is_set():
                self.finished.emit(None)
                return

        # ── Step 2: Broadcast storm analysis (~6 s) — skipped for "noconn" ───
        if _run_storm:
            self.progress.emit(55, "Scanning for broadcast problems…")
            try:
                from modules import storm_analyser
                storm_result = storm_analyser.scan(duration=6)
            except Exception:
                log.exception("diagnosis: storm_analyser failed, skipping")
            if getattr(storm_result, "storm_level", "UNKNOWN") == "UNKNOWN":
                not_checked.append("broadcast storms")
            if self._stop.is_set():
                self.finished.emit(None)
                return

        # ── Step 3: Rogue device fingerprint (fast ARP scan) ──────────────────
        self.progress.emit(65, "Scanning for problem devices…")
        try:
            from modules import rogue_device
            rd_result = rogue_device.scan(get_offenders_path())
            fingerprint_devices = rd_result.get("devices", [])
        except Exception:
            log.exception("diagnosis: rogue_device failed, skipping")
        if self._stop.is_set():
            self.finished.emit(None)
            return

        # ── Step 4: STP / rogue bridge detection (~6 s) — skipped for "slow" / "noconn"
        if _run_stp:
            self.progress.emit(75, "Listening for network loops…")
            try:
                from modules import stp_detector
                heard = stp_detector.scan(
                    gateway_mac=self._gateway_mac,
                    on_bpdu=stp_bpdus.append,
                    on_error=lambda msg: log.warning("stp_detector: %s", msg),
                    duration=6,
                    stop_event=self._stop,
                )
                loops_listened = not (heard or {}).get("error")
            except Exception:
                log.exception("diagnosis: stp_detector failed, skipping")
            if not loops_listened:
                not_checked.append("network loops")
            if self._stop.is_set():
                self.finished.emit(None)
                return

        # ── Step 5: Correlate all findings ────────────────────────────────────
        self.progress.emit(95, "Putting it all together…")
        recent_alerts: Optional[list] = None
        if self._store is not None:
            try:
                recent_alerts = self._store.get_recent_alerts(hours=24.0, limit=200)
            except Exception:
                recent_alerts = None  # non-fatal — recent-alert correlation is best-effort
        try:
            result = correlate(
                diag_result=diag_result,
                storm_result=storm_result,
                stp_bpdus=stp_bpdus if loops_listened else (stp_bpdus or None),
                fingerprint_devices=fingerprint_devices or None,
                gateway_mac=self._gateway_mac,
                recent_alerts=recent_alerts,
                layer_watch=watch_result,
                ipv6_check=ipv6_result,
                path_mtu=mtu_result,
                reachability_hint=self._reachability_hint,
            )
        except Exception:
            log.exception("diagnosis: correlate failed")
            self.finished.emit(None)
            return

        result.not_checked = not_checked
        self.finished.emit(result)
