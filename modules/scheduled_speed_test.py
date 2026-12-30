"""
modules/scheduled_speed_test.py — probe callable for ProactiveProbeWorker
(Sprint 3) that runs a background speed test, persists it, and returns the
context evaluate_baseline_metrics() needs to check for a BASELINE_DROP.

Architecture rules
-------------------
  • Pure Python — no PyQt6, no ui/ imports (ARCH RULE 3).
  • Delegates to modules.speed_tester.run_test() — the existing 3-tier
    backend cascade (RULE 24). Never reimplement it here.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, List, Optional

from modules.metric_store import MetricStore
from modules.network_infrastructure import hw_state
from modules import speed_tester
from modules.speed_tester_backends import raise_if_stopped


#: record_speed_test() argument -> key of the modem reading, as SpeedTestPage saves them.
_SIGNAL_FIELDS = {
    "network_type": "network_type", "signal_bars": "signal_bars",
    "nr5g_rsrp": "nr5g_rsrp_dbm", "nr5g_sinr": "nr5g_sinr_db", "nr5g_band": "nr5g_band",
    "nr5g_rsrq": "nr5g_rsrq_db", "nr5g_pci": "nr5g_pci", "nr5g_arfcn": "nr5g_arfcn",
    "lte_rsrp": "lte_rsrp_dbm", "lte_snr": "lte_snr_db", "lte_band": "lte_band",
    "lte_rsrq": "lte_rsrq_db", "lte_pci": "lte_pci", "lte_earfcn": "lte_earfcn",
    "cell_id": "cell_id", "enb_id": "enb_id", "mcc": "mcc", "mnc": "mnc", "wan_ip": "wan_ip",
}


@dataclass
class ScheduledSpeedTestResult:
    download_mbps: float
    upload_mbps: float
    ping_ms: float
    prior_downloads: List[float]
    current_sinr: Optional[float] = None
    prior_sinr: List[float] = None  # type: ignore[assignment]
    # 3d: which server this test and each prior test ran on ("" = unknown), so the
    # drop check can compare like with like. prior_servers is in prior_downloads' order.
    server_name: str = ""
    prior_servers: List[str] = None  # type: ignore[assignment]
    # The pure-Python backend reads far below the other two on a fast line, so its
    # number is saved but must not be judged as a drop against their history.
    low_accuracy: bool = False

    def __post_init__(self) -> None:
        if self.prior_sinr is None:
            self.prior_sinr = []
        if self.prior_servers is None:
            self.prior_servers = []

    @property
    def failed(self) -> bool:
        """True when the test measured nothing (server stopped answering). It is still
        saved, but it is not a speed and must not be judged as a drop."""
        from modules.speed_tester_backends import is_failed_speed_test
        return is_failed_speed_test(self.download_mbps, self.ping_ms)


def run_scheduled_speed_test(
    store: MetricStore, server_id: Optional[str] = None,
    preferred_location: Optional[str] = None,
    should_stop: Optional[Callable[[], bool]] = None,
) -> ScheduledSpeedTestResult:
    """
    Run one speed test, persist it via MetricStore, and return the result
    plus prior download-speed history (for BASELINE_DROP evaluation).

    Prior history is queried *before* the new result is persisted, so it
    never includes the test this call is about to record.

    V6 Sprint 5.2 — also reads the most recent modem_signal_log entries
    (populated independently by the always-on modem monitor, if a 5G modem
    plugin is configured) so evaluate_baseline_metrics() can tell a radio
    problem apart from an ISP problem. Absent any modem plugin, this is
    simply an empty list and current_sinr stays None — no behavior change.

    server_id: resolved by the caller via speed_tester.resolve_server_id() from
    the user's pinned server / preferred location, if any — so scheduled tests
    apply the same location correction manual tests do instead of always
    falling back to auto-best (see the Speed Test wrong-country server fix).
    preferred_location: where to look for a replacement if that server is gone.
    should_stop: ends the test at once when it is true. Then nothing is saved, and
    SpeedTestStopped is raised (RULE-SHUT1).
    """
    history = store.query_speed_test_history(hours=1440.0, limit=400)
    prior_downloads = [p.download_mbps for p in history]
    prior_servers = [p.server_name or "" for p in history]

    modem_points = store.query_modem_signal_log(hours=1440.0, limit=200)
    current_sinr = modem_points[0].nr5g_sinr if modem_points else None
    prior_sinr = [p.nr5g_sinr for p in modem_points[1:] if p.nr5g_sinr is not None]

    signal = hw_state.current_modem_signal()
    result = speed_tester.run_test(server_id=server_id, preferred_location=preferred_location,
                                   should_stop=should_stop)
    raise_if_stopped(should_stop)
    # A test that starts with the app is ahead of the modem's first answer, which comes meanwhile.
    signal = signal or hw_state.current_modem_signal() or {}

    store.record_speed_test(
        download_mbps=result.download_mbps,
        upload_mbps=result.upload_mbps,
        ping_ms=result.ping_ms,
        server_name=result.server_name,
        server_city=result.server_city,
        server_country=result.server_country,
        **{column: signal.get(key) for column, key in _SIGNAL_FIELDS.items()},
    )

    return ScheduledSpeedTestResult(
        download_mbps=result.download_mbps,
        upload_mbps=result.upload_mbps,
        ping_ms=result.ping_ms,
        prior_downloads=prior_downloads,
        current_sinr=current_sinr,
        prior_sinr=prior_sinr,
        server_name=result.server_name or "",
        prior_servers=prior_servers,
        low_accuracy=result.backend == speed_tester.PURE_PYTHON_BACKEND,
    )
