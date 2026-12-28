"""
tabs_analysis.py — _AnalysisTabsMixin: IPv6, Cloud Metadata, Correlator, IoT Baseline, Benchmark tab builders.

Extracted from ui/dashboard.py (Sprint 13) to keep that file within budget.
Dashboard inherits _AnalysisTabsMixin.
"""
from __future__ import annotations

import logging

from PyQt6.QtCore import Qt, QSettings, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QFont

from modules.scan_persistence import persist_alert, record_grade
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel,
    QPushButton, QSpinBox, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget,
)

from ui.nav.labels import NavLabel as L
from ui.npcap_banner import NpcapMissingBanner
from ui.tabs_helpers import RunButtons, _page_header, _table
from ui.widgets.empty_state_card import EmptyStateCard
from ui import styles as _s
from ui import worker_error_catalogue as WE
from ui.error_display import (
    record_worker_error, show_error_dialog, show_worker_error, worker_error_text,
)


# RULE-WIN28: the IoT alert drain takes a bounded batch per tick so the event loop always runs,
# and the alert table keeps only the newest rows (the status line reports the total).
_IOT_DRAIN_PER_TICK = 50
_IOT_ALERT_ROWS_MAX = 500


class _CorrelatorPage(QWidget):
    """Each time it comes on screen, there can be something new to analyse."""
    shown = pyqtSignal()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.shown.emit()


def _correlator_inputs(host) -> "tuple[list, list]":
    """What the Root Cause Correlator can judge now, and what has no result yet, as named in the app.

    The list of devices is no such input: it only names the device behind a storm."""
    log = host._logger_worker.get_summary() if host._logger_worker else None
    inputs = [
        (L.ROGUE_BRIDGE_STP, host._m2_result is not None),
        (L.BROADCAST_STORM, host._m3_result is not None),
        ("the Health Check in Network Grade", host._diag_result is not None),
        (L.NETWORK_LOGGER, log is not None and log.total_pings > 0),
    ]
    return [str(name) for name, there in inputs if there], [str(name) for name, there in inputs if not there]


def _in_words(names: list) -> str:
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


class _AnalysisTabsMixin:
    """Mixin providing analysis tab builders for Dashboard.

    Extracted from ui/dashboard.py (Sprint 13).
    Requires self._m1_result, self._m2_result, self._m3_result,
    self._diag_result, self._logger_worker, self._net_info, self._store,
    self._overview_page, self._home_page, self._monitor_overview_page,
    and self._nav_rail_go_to() to be provided by the host Dashboard class.
    """

    def _build_ipv6_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        top = QHBoxLayout()
        title = QLabel("IPv6 Devices")
        title.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
        _s.themed_ss(title, "color:{TEXT_PRIMARY}; font-size:18px; font-weight:bold; background:transparent; border:none;")
        top.addWidget(title)
        top.addStretch()
        self._btn_ipv6_scan = QPushButton("▶  Scan IPv6")
        self._btn_ipv6_scan.setObjectName("btnDiag")
        self._btn_ipv6_scan.setFixedHeight(34)
        self._btn_ipv6_scan.clicked.connect(self._start_ipv6_scan)
        top.addWidget(self._btn_ipv6_scan)
        lay.addLayout(top)

        self._ipv6_status = QLabel(
            "Reads the OS IPv6 neighbour cache, then actively pings fe80::/8 on each interface."
        )
        _s.themed_ss(self._ipv6_status, "color:{TEXT_SECONDARY}; font-size:11px;")
        lay.addWidget(self._ipv6_status)

        self._ipv6_table = _table(["IPv6 Address", "MAC Address", "IPv4 Address", "State", "Source"])
        self._ipv6_table.setColumnWidth(0, 340)
        self._ipv6_table.setColumnWidth(1, 150)
        self._ipv6_table.setColumnWidth(2, 120)
        self._ipv6_table.setColumnWidth(3, 110)
        self._ipv6_table.setColumnWidth(4, 80)
        lay.addWidget(self._ipv6_table, 1)
        return w

    @pyqtSlot()
    def _start_ipv6_scan(self):
        if self._ipv6_worker and self._ipv6_worker.isRunning():
            return
        from workers.scan_worker import IPv6Worker
        self._ipv6_table.setRowCount(0)
        self._btn_ipv6_scan.setEnabled(False)
        self._ipv6_worker = IPv6Worker()
        self._ipv6_worker.result.connect(self._on_ipv6_result)
        self._ipv6_worker.status.connect(self._ipv6_status.setText)
        self._ipv6_worker.error.connect(
            lambda e: show_worker_error(self._ipv6_status, e, WE.IPV6),
            Qt.ConnectionType.QueuedConnection,
        )
        self._ipv6_worker.finished.connect(
            lambda: self._btn_ipv6_scan.setEnabled(True),
            Qt.ConnectionType.QueuedConnection,
        )
        self._ipv6_worker.start()


    # ── Cloud Metadata tab (Recon) ────────────────────────────────────────────

    def _build_recon_cloud_metadata_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        top = QHBoxLayout()
        title = QLabel("☁  Cloud Metadata Detection")
        title.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
        _s.themed_ss(title, "color:{TEXT_PRIMARY}; font-size:18px; font-weight:bold; background:transparent; border:none;")
        top.addWidget(title)
        top.addStretch()
        self._btn_cloud_scan = QPushButton("▶  Run Check")
        self._btn_cloud_scan.setObjectName("btnDiag")
        self._btn_cloud_scan.setFixedHeight(34)
        self._btn_cloud_scan.clicked.connect(self._start_cloud_metadata)
        top.addWidget(self._btn_cloud_scan)
        lay.addLayout(top)

        self._cloud_status = QLabel(
            "Probes 169.254.169.254 (AWS/Azure/GCP) to detect if this machine is inside a cloud VM. "
            "Also checks network devices for SSRF metadata-proxy exposure."
        )
        self._cloud_status.setWordWrap(True)
        _s.themed_ss(self._cloud_status, "color:{TEXT_SECONDARY}; font-size:11px;")
        lay.addWidget(self._cloud_status)

        # Local IMDS result card
        self._cloud_local_box = QTextEdit()
        self._cloud_local_box.setReadOnly(True)
        self._cloud_local_box.setMaximumHeight(180)
        _s.themed_ss(self._cloud_local_box, "background:{BG_CARD}; color:{TEXT_PRIMARY}; font-size:11px;"
            "border:1px solid {BORDER}; border-radius:{CARD_RADIUS}; padding:6px;")
        self._cloud_local_box.setPlaceholderText(
            "IMDS probe result will appear here — runs in < 1 second per provider."
        )
        lay.addWidget(self._cloud_local_box)

        net_lbl = QLabel("  Network SSRF Exposure  (devices that proxy 169.254.169.254):")
        _s.themed_ss(net_lbl, "color:{TEXT_SECONDARY}; font-size:11px; padding-top:4px;")
        lay.addWidget(net_lbl)
        self._cloud_network_table = _table(
            ["Device IP", "MAC", "Hostname", "Exposed?", "Risk", "Finding"]
        )
        self._cloud_network_table.setColumnWidth(0, 120)
        self._cloud_network_table.setColumnWidth(1, 140)
        self._cloud_network_table.setColumnWidth(2, 140)
        self._cloud_network_table.setColumnWidth(3, 75)
        self._cloud_network_table.setColumnWidth(4, 70)
        lay.addWidget(self._cloud_network_table, 1)
        return w

    @pyqtSlot()
    def _start_cloud_metadata(self):
        if self._cloud_worker and self._cloud_worker.isRunning():
            return
        from workers.scan_worker import CloudMetadataWorker
        self._cloud_local_box.clear()
        self._cloud_network_table.setRowCount(0)
        self._btn_cloud_scan.setEnabled(False)
        self._cloud_status.setText("Probing IMDS endpoints…")
        self._nav_set_scan_state(L.CLOUD_METADATA_PROBE, "running")
        # Pass in last known devices if available
        devices = getattr(self, "_last_scan_devices", [])
        self._cloud_worker = CloudMetadataWorker(devices=devices)
        self._cloud_worker.local_result.connect(self._on_cloud_local_result)
        self._cloud_worker.network_result.connect(self._on_cloud_network_result)
        self._cloud_worker.status.connect(self._cloud_status.setText)
        self._cloud_worker.error.connect(
            lambda e: show_worker_error(self._cloud_status, e, WE.CLOUD_METADATA),
            Qt.ConnectionType.QueuedConnection,
        )
        self._cloud_worker.error.connect(
            lambda e: self._nav_set_scan_state(L.CLOUD_METADATA_PROBE, "error", error=e),
            Qt.ConnectionType.QueuedConnection,
        )
        self._cloud_worker.finished.connect(
            lambda: self._btn_cloud_scan.setEnabled(True),
            Qt.ConnectionType.QueuedConnection,
        )
        self._cloud_worker.start()

    @pyqtSlot(object)


    # ── Log chart handler ─────────────────────────────────────────────────────

    @pyqtSlot()
    def _view_log_chart(self):
        if not self._log_chart_summary:
            return
        try:
            if getattr(self, "_chart_window", None) and self._chart_window.isVisible():
                self._chart_window.raise_()
                self._chart_window.activateWindow()
                return
        except RuntimeError:
            pass  # non-fatal
        try:
            from modules.log_chart import build_figure
            from ui.dashboard import _make_chart_window
            self._btn_log_chart.setEnabled(False)
            self._log_status_lbl.setText("Rendering chart…")
            fig = build_figure(self._log_chart_summary)
            self._chart_window = _make_chart_window(fig)
            self._chart_window.show()
            self._chart_window.raise_()
            self._chart_window.activateWindow()
            self._log_status_lbl.setText("Chart opened.")
        except Exception as exc:
            show_worker_error(self._log_status_lbl, exc, WE.LOG_CHART)
        finally:
            self._btn_log_chart.setEnabled(True)

    # ── Root Cause Analysis (Correlator) tab ─────────────────────────────────

    def _build_correlator_tab(self) -> QWidget:
        w = _CorrelatorPage()
        w.shown.connect(self._show_correlator_inputs)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 8, 8, 8)

        info = QLabel(
            "Puts together what Rogue Bridge (STP), Broadcast Storm, the Health Check in Network Grade "
            "and Network Logger have measured, and names the most likely cause first. It tells a fault "
            "in your home network from one at your provider."
        )
        info.setWordWrap(True)
        _s.themed_ss(info, "color:{TEXT_SECONDARY};font-size:11px;padding:4px 0;")

        self._corr_status = QLabel("")
        _s.themed_ss(self._corr_status, "color:{TEXT_SECONDARY};font-size:11px;padding:4px 0;")
        self._corr_status.setWordWrap(True)

        # Verdict banner
        self._corr_verdict = QLabel("Not analysed yet.")
        self._corr_analysed = False
        self._corr_verdict.setWordWrap(True)
        _s.themed_ss(self._corr_verdict, "background:{BG_CARD}; color:{TEXT_PRIMARY}; border:2px solid {BORDER}; "
            "border-radius:4px; padding:10px 14px; font-size:13px; font-weight:bold;")

        ctrl = QHBoxLayout()
        btn_analyse = QPushButton("Analyse Root Cause Now")
        btn_analyse.setObjectName("btnScan")
        btn_analyse.setToolTip(_s.safe_tooltip("Put the results together and list the likely causes, the worst first."))
        btn_analyse.clicked.connect(self._run_correlator)
        ctrl.addWidget(btn_analyse)
        ctrl.addStretch()

        # Findings table
        self._corr_table = _table([
            "Severity", "Category", "Source", "What's Wrong", "How to Fix It"
        ])
        self._corr_table.setColumnWidth(0, 80)
        self._corr_table.setColumnWidth(1, 200)
        self._corr_table.setColumnWidth(2, 160)
        self._corr_table.setColumnWidth(3, 300)

        lay.addWidget(info)
        lay.addWidget(self._corr_verdict)
        lay.addWidget(self._corr_status)
        lay.addLayout(ctrl)
        lay.addWidget(self._corr_table, 1)
        return w

    @pyqtSlot()
    def _show_correlator_inputs(self) -> None:
        """Before an analysis: what there is to analyse, or what to do when there is nothing."""
        if self._corr_analysed:
            return              # the status says what that analysis used
        there, missing = _correlator_inputs(self)
        if there:
            self._corr_verdict.setText("Not analysed yet.")
            self._corr_status.setText(
                f"Ready to analyse: {_in_words(there)}."
                + (f" No result yet: {_in_words(missing)}." if missing else ""))
        else:
            self._corr_verdict.setText("There is nothing to analyse yet.")
            self._corr_status.setText(
                "None of these checks has a result yet. If something is wrong now, “What's Wrong?” "
                "runs its own checks.")

    @pyqtSlot()
    def _run_correlator(self):
        import datetime
        from PyQt6.QtGui import QColor
        try:
            from modules.root_cause_correlator import correlate
            from ui.pages.diagnosis_page import _sev_label
            from workers.probe_check_worker import probe_reachability_hint_on

            there, missing = _correlator_inputs(self)
            if not there:       # nothing was measured: that is not "No fault was found" (RULE-SURF1)
                self._show_correlator_inputs()
                return

            # Gather available results — everything is optional
            diag   = self._diag_result
            m3_res = self._m3_result   # StormResult
            m1_dev = self._m1_result.get("devices", []) if self._m1_result else []
            gw_mac = self._net_info.get("gateway_mac", None) if self._net_info else None

            # Collect BPDU list from m2 result if present
            bpdus = []
            if self._m2_result and "bpdus" in self._m2_result:
                bpdus = self._m2_result["bpdus"]

            # Log summary from logger worker
            log_summary = None
            if self._logger_worker:
                try:
                    log_summary = self._logger_worker.get_summary()
                except Exception:
                    pass  # non-fatal — logger worker may be unavailable

            result = correlate(
                diag_result=diag,
                storm_result=m3_res,
                stp_bpdus=bpdus,
                fingerprint_devices=m1_dev,
                log_summary=log_summary,
                gateway_mac=gw_mac,
                reachability_hint=probe_reachability_hint_on(),
            )

            # Update verdict banner colour
            sev_colors = {
                "CRITICAL": _s.RED, "HIGH": _s.RED, "MEDIUM": _s.AMBER,
                "LOW": _s.GREEN, "INFO": _s.TEXT_SECONDARY,
            }
            banner_color = sev_colors.get(result.global_severity, _s.TEXT_SECONDARY)
            self._corr_verdict.setStyleSheet(
                f"background:{_s.BG_CARD}; color:{banner_color}; "
                f"border:2px solid {banner_color}; border-radius:4px; "
                "padding:10px 14px; font-size:13px; font-weight:bold;"
            )
            self._corr_verdict.setText(
                result.plain_summary if result.findings else
                "No fault was found in these results. If the problem comes and goes, run “What's Wrong?” "
                "while it is happening.")

            # Populate findings table
            self._corr_table.setRowCount(0)
            for f in result.findings:
                row = self._corr_table.rowCount()
                self._corr_table.insertRow(row)
                color = sev_colors.get(f.severity, _s.TEXT_SECONDARY)
                for col, val in enumerate([
                    _sev_label(f.severity), f.category, f.source, f.headline, f.remediation
                ]):
                    item = QTableWidgetItem(str(val))
                    item.setToolTip(_s.safe_tooltip(str(val)))      # what to do ends in "…" here
                    if col in (0, 1):
                        item.setForeground(QColor(color))
                    self._corr_table.setItem(row, col, item)

            self._corr_analysed = True
            self._corr_status.setText(
                f"Analysed at {datetime.datetime.now():%H:%M}, from {_in_words(there)}."
                + (f" No result yet, so not part of it: {_in_words(missing)}." if missing else ""))

        except Exception as exc:
            show_worker_error(self._corr_status, exc, WE.ROOT_CAUSE)

    # ── IoT Behavioural Baseline tab ─────────────────────────────────────────

    def _build_iot_baseline_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.addWidget(_page_header(
            "IoT Behaviour",
            "Compares current traffic for any device against its normal pattern"
            " — deviations often indicate compromise, malfunction, or unusual activity.",
        ))
        lay.addWidget(NpcapMissingBanner(parent=w))

        info = QLabel(
            "NetSentinel learns what traffic is normal for every device on your network "
            "— IoT gadgets, laptops, phones, anything with an IP — and alerts you if one "
            "behaves differently, e.g. suddenly port-scanning, contacting an unusual server, "
            "flooding traffic, or a normally-quiet device becoming active. "
            "Run a Devices scan first, then click Learn to capture a baseline."
        )
        info.setWordWrap(True)
        _s.themed_ss(info, "color:{TEXT_SECONDARY};font-size:11px;padding:4px 0;")

        self._iot_status = QLabel("Nothing learned yet. After a device scan, click Learn.")
        _s.themed_ss(self._iot_status, "color:{TEXT_SECONDARY};font-size:11px;padding:4px 0;")
        self._iot_status.setWordWrap(True)

        ctrl = QHBoxLayout()
        btn_learn = QPushButton("Learn Normal Behaviour (60 s)")
        btn_learn.setObjectName("btnNetRefresh")
        btn_learn.setToolTip(_s.safe_tooltip(
            "Sniffs traffic for 60 seconds to record which servers and ports each IoT device normally uses."
        ))
        btn_learn.clicked.connect(self._run_iot_learn)

        btn_monitor = QPushButton("Start Anomaly Monitor")
        btn_monitor.setObjectName("btnScan")
        btn_monitor.setToolTip(_s.safe_tooltip("Continuously watches IoT device traffic and alerts on deviations from the baseline."))
        btn_monitor.clicked.connect(self._run_iot_monitor)

        btn_stop = QPushButton("⏹  Stop Monitor")
        btn_stop.setObjectName("btnNetRefresh")
        btn_stop.clicked.connect(self._stop_iot_monitor)

        self._iot_learn_duration = QSpinBox()
        self._iot_learn_duration.setRange(30, 600)
        self._iot_learn_duration.setValue(60)
        self._iot_learn_duration.setSuffix(" s")
        self._iot_learn_duration.setToolTip(_s.safe_tooltip("How many seconds to observe traffic during the learning phase"))
        self._iot_learn_duration.setFixedWidth(_s.SPINBOX_WIDTH_WITH_SUFFIX)
        # background-color/color/font-size ONLY -- the global MAIN_STYLE QSpinBox
        # rule has border/padding, which makes the +/- buttons unclickable under
        # windows11 (see style_spinbox() docstring) -- override it here.
        _s.themed_ss(self._iot_learn_duration, "QSpinBox {{ background:{BG_DARK}; font-size:11px; color:{TEXT_PRIMARY}; }}")
        _s.style_spinbox(self._iot_learn_duration)

        ctrl.addWidget(btn_learn)
        ctrl.addWidget(self._iot_learn_duration)
        ctrl.addSpacing(12)
        ctrl.addWidget(btn_monitor)
        ctrl.addWidget(btn_stop)
        ctrl.addStretch()

        # Baseline summary table
        self._iot_baseline_table = _table([
            "Device", "IP", "MAC", "Type", "Known IPs", "Known Ports", "Avg pps", "Learned"
        ])
        self._iot_baseline_table.setColumnWidth(0, 200)
        self._iot_baseline_table.setColumnWidth(1, 110)
        self._iot_baseline_table.setColumnWidth(2, 145)
        self._iot_baseline_table.setColumnWidth(3, 150)
        self._iot_baseline_table.setColumnWidth(4, 85)
        self._iot_baseline_table.setColumnWidth(5, 105)
        self._iot_baseline_table.setColumnWidth(6, 65)

        # Live alert table
        alerts_lbl = QLabel("Live Anomaly Alerts")
        _s.themed_ss(alerts_lbl, "color:{ACCENT_LITE};font-size:12px;font-weight:bold;padding:6px 0 2px 0;")
        self._iot_alert_table = _table([
            "Time", "Device", "Alert Type", "Severity", "Detail", "Remediation", "Action"
        ])
        self._iot_alert_table.setColumnWidth(0, 75)
        self._iot_alert_table.setColumnWidth(1, 170)
        self._iot_alert_table.setColumnWidth(2, 130)
        self._iot_alert_table.setColumnWidth(3, 75)
        self._iot_alert_table.setColumnWidth(4, 300)
        self._iot_alert_table.setColumnWidth(5, 180)
        self._iot_alert_table.setColumnWidth(6, 110)

        lay.addWidget(info)
        lay.addWidget(self._iot_status)
        lay.addLayout(ctrl)
        lay.addWidget(self._iot_baseline_table)
        lay.addWidget(alerts_lbl)
        lay.addWidget(self._iot_alert_table, 1)

        self._iot_monitor_obj = None
        # RULE-WIN27: the Learn/Monitor threads only emit, tagged with a run id; these slots do
        # every widget write on the GUI thread and drop a stopped or superseded run's signals.
        self._iot_run_seq = 0
        self._iot_learn_run = None
        self._iot_monitor_run = None
        self._iot_learn_buttons = RunButtons(btn_learn)
        self._iot_monitor_buttons = RunButtons(btn_monitor, btn_stop)
        self._iot_progress.connect(self._on_iot_progress)
        self._iot_ready.connect(self._on_iot_ready)
        self._iot_failed.connect(self._on_iot_failed)
        return w

    def _populate_iot_baseline_table(self, baselines: dict) -> None:
        self._iot_baseline_table.setRowCount(0)
        for mac, b in baselines.items():
            row = self._iot_baseline_table.rowCount()
            self._iot_baseline_table.insertRow(row)
            label = b.model or b.vendor or mac
            for col, val in enumerate([
                label, b.ip, mac, b.device_type,
                str(len(b.known_ips)), str(len(b.known_ports)),
                f"{b.avg_pps:.1f}", b.learned_at[:10] if b.learned_at else "—",
            ]):
                self._iot_baseline_table.setItem(row, col, QTableWidgetItem(str(val)))

    @pyqtSlot()
    def _run_iot_learn(self):
        if not self._m1_result:
            self._iot_status.setText("⚠ Scan your network first, so that the devices are known.")
            return
        devices = self._m1_result.get("devices", [])
        duration = self._iot_learn_duration.value()
        self._iot_status.setText(f"Learning for {duration} s — keep devices active…")
        try:
            from modules.iot_baseline import learn
            run = self._iot_new_run()
            self._iot_learn_run = run
            self._iot_learn_buttons.set_running(True)

            def _do_learn():
                # Off the GUI thread: emit only (RULE-WIN27).
                try:
                    baselines = learn(
                        devices=devices, duration_s=duration,
                        progress_cb=lambda m: self._iot_progress.emit(run, m),
                    )
                except Exception as exc:
                    self._iot_failed.emit(run, exc)
                else:
                    self._iot_ready.emit(run, baselines)
            import threading
            threading.Thread(target=_do_learn, daemon=True).start()
        except Exception as exc:
            # Only starting the thread is guarded here; a failure inside it arrives as _iot_failed.
            self._iot_learn_ended()
            show_worker_error(self._iot_status, exc, WE.IOT_LEARN)

    @pyqtSlot()
    def _run_iot_monitor(self):
        try:
            from modules.iot_baseline import load_or_create
            from PyQt6.QtGui import QColor

            if not self._m1_result:
                self._iot_status.setText("⚠ Scan your network first, so that the devices are known.")
                return

            devices = self._m1_result.get("devices", [])

            import threading
            import queue as _q
            from PyQt6.QtCore import QTimer as _QTimer

            _IOT_INVESTIGATE_TARGET = {
                "SYN_SCAN":       "Port Scan (TCP)",
                "NEW_PORT":       "Port Scan (TCP)",
                "NEW_DEST":       "Threat Intel",
                "METADATA_PROBE": "Cloud Metadata Probe",
                "RATE_SPIKE":     "Live Bandwidth",
            }

            # A second Start must not orphan the first sniffer or its drain timer.
            self._halt_iot_monitor()

            # IoT alerts arrive from Scapy's AsyncSniffer thread; calling Qt widget
            # methods from that thread causes access violations (P1 crash). Use a
            # thread-safe queue and a main-thread QTimer to drain it safely.
            self._iot_queue = _q.Queue()
            self._iot_alert_total = self._iot_alert_table.rowCount()

            def _drain_iot_alerts():
                table = self._iot_alert_table
                last = None
                for _ in range(_IOT_DRAIN_PER_TICK):
                    try:
                        alert = self._iot_queue.get_nowait()
                    except _q.Empty:
                        break  # queue exhausted — the timer comes back for new alerts
                    last = alert
                    self._iot_alert_total += 1
                    row = table.rowCount()
                    table.insertRow(row)
                    sev_color = _s.RED if alert.severity == "CRITICAL" else (_s.AMBER if alert.severity == "HIGH" else _s.BLUE)
                    for col, val in enumerate([
                        alert.timestamp[11:19], alert.device_label,
                        alert.alert_type.replace("_", " ").title(),
                        alert.severity, alert.detail, alert.remediation,
                    ]):
                        item = QTableWidgetItem(str(val))
                        if col in (2, 3):
                            item.setForeground(QColor(sev_color))
                        table.setItem(row, col, item)
                    target = _IOT_INVESTIGATE_TARGET.get(alert.alert_type, "Devices")
                    inv_btn = QPushButton("Investigate →")
                    inv_btn.setFlat(True)
                    _s.themed_ss(inv_btn, "color:{ACCENT_LITE};font-size:11px;text-align:left;padding:2px 4px;")
                    inv_btn.clicked.connect(lambda _checked, t=target: self._nav_rail_go_to(t))
                    table.setCellWidget(row, 6, inv_btn)
                    if table.rowCount() > _IOT_ALERT_ROWS_MAX:
                        table.removeRow(0)  # keep the newest; the status line reports the total
                    # V6 Sprint 2 — IOT_BEHAVIOR: route the same signal through
                    # AlertEngine so it becomes a real toast/digest alert instead
                    # of a page-only table row.
                    if self._alert_engine is not None:
                        for a in self._alert_engine.evaluate_iot_behavior_checks([alert]):
                            self._surface_alert_in_app(a)
                            self._home_page.on_alert(a)
                            if self._store is not None:
                                try:
                                    persist_alert(self._store, a)
                                except Exception:
                                    pass  # non-fatal — persistence failure must not block the drain loop
                if last is None:
                    return
                table.scrollToBottom()
                shown = table.rowCount()
                total = self._iot_alert_total
                note = f" — {total} alerts, showing the latest {shown}" if total > shown else ""
                self._iot_status.setText(f"⚠ Alert: {last.alert_type} on {last.device_label}{note}")
                if hasattr(self, "_monitor_overview_page"):
                    self._monitor_overview_page.set_iot_anomaly_count(total)

            self._iot_drain_timer = _QTimer(self)
            self._iot_drain_timer.setInterval(100)
            self._iot_drain_timer.timeout.connect(_drain_iot_alerts)
            self._iot_drain_timer.start()

            run = self._iot_new_run()
            self._iot_monitor_run = run
            self._iot_monitor_buttons.set_running(True)

            def _start():
                # Off the GUI thread: load (or learn) the baselines and emit only (RULE-WIN27).
                # The monitor is built in _start_iot_monitor on the GUI thread, where Stop can reach it.
                try:
                    baselines = load_or_create(
                        devices=devices,
                        progress_cb=lambda m: self._iot_progress.emit(run, m),
                    )
                except Exception as exc:
                    self._iot_failed.emit(run, exc)
                else:
                    self._iot_ready.emit(run, baselines)

            threading.Thread(target=_start, daemon=True).start()

        except Exception as exc:
            # Only starting the thread is guarded here; a failure inside it arrives as _iot_failed.
            self._halt_iot_monitor()
            show_worker_error(self._iot_status, exc, WE.IOT_MONITOR)

    @pyqtSlot()
    def _stop_iot_monitor(self):
        self._halt_iot_monitor()
        self._iot_status.setText("Anomaly monitor stopped.")

    def _iot_new_run(self) -> int:
        self._iot_run_seq += 1
        return self._iot_run_seq

    def _halt_iot_monitor(self) -> None:
        """End the monitor run: its late signals are dropped; its sniffer and drain timer stop."""
        self._iot_monitor_run = None
        self._iot_monitor_buttons.set_running(False)
        if self._iot_monitor_obj:
            self._iot_monitor_obj.stop()
            self._iot_monitor_obj = None
        if getattr(self, "_iot_drain_timer", None) is not None:
            self._iot_drain_timer.stop()
            self._iot_drain_timer = None

    def _iot_learn_ended(self) -> None:
        self._iot_learn_run = None
        self._iot_learn_buttons.set_running(False)

    def _iot_run_kind(self, run: int) -> str:
        """``learn``/``monitor`` for the current run of that kind; "" for a stopped or superseded one."""
        if run == self._iot_monitor_run:
            return "monitor"
        if run == self._iot_learn_run:
            return "learn"
        return ""

    @pyqtSlot(int, str)
    def _on_iot_progress(self, run: int, msg: str) -> None:
        if self._iot_run_kind(run):
            self._iot_status.setText(msg)

    @pyqtSlot(int, object)
    def _on_iot_ready(self, run: int, baselines) -> None:
        kind = self._iot_run_kind(run)
        if kind == "learn":
            self._iot_learn_ended()
            self._populate_iot_baseline_table(baselines)
            self._iot_status.setText(
                f"Baseline learned for {len(baselines)} IoT device(s). "
                "Click 'Start Anomaly Monitor' to watch for deviations."
            )
        elif kind == "monitor":
            self._start_iot_monitor(run, baselines)

    @pyqtSlot(int, object)
    def _on_iot_failed(self, run: int, raw) -> None:
        kind = self._iot_run_kind(run)
        if kind == "learn":
            self._iot_learn_ended()
            show_worker_error(self._iot_status, raw, WE.IOT_LEARN_RUN)
        elif kind == "monitor":
            self._halt_iot_monitor()
            show_worker_error(self._iot_status, raw, WE.IOT_MONITOR_RUN)

    def _start_iot_monitor(self, run: int, baselines) -> None:
        from modules.iot_baseline import IoTMonitor

        if not baselines:
            self._halt_iot_monitor()
            self._iot_status.setText("⚠ No IoT baselines — run Learn first.")
            return
        self._populate_iot_baseline_table(baselines)
        self._iot_monitor_obj = IoTMonitor(
            baselines=baselines,
            on_alert=self._iot_queue.put,  # Scapy's sniffer thread: the queue is the hand-off
            on_error=lambda m: self._iot_failed.emit(run, m),
        )
        self._iot_monitor_obj.start()
        if run == self._iot_monitor_run:  # an on_error inside start() has already ended the run
            self._iot_status.setText(
                f"Monitoring {len(baselines)} IoT device(s) — watching for anomalies…"
            )

    # ── Network Grade (Benchmark) tab ─────────────────────────────────────────

    def _build_benchmark_tab(self) -> QWidget:
        from PyQt6.QtWidgets import QStackedWidget as _SW
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 8, 8, 8)

        # Content stack: page 0 = empty state, page 1 = grade content
        self._bm_stack = _SW()

        # ── Page 0: empty state ────────────────────────────────────────────────
        _empty = EmptyStateCard(
            icon="◎",
            title="No network grade yet",
            what_it_shows=(
                "A grade from A to F for speed, delay, stability and device safety, "
                "with what to improve."
            ),
            why_it_matters="Shows what to fix first.",
            btn_label="Scan & Grade",
        )
        _empty.clicked.connect(self._scan_and_grade)
        self._bm_stack.addWidget(_empty)

        # ── Page 1: grade content ──────────────────────────────────────────────
        _content_w = QWidget()
        _cl = QVBoxLayout(_content_w)
        _cl.setContentsMargins(0, 0, 0, 0)
        _cl.setSpacing(6)

        info = QLabel(
            "Compares your network against a 'Perfect Home Network' baseline and gives "
            "an A–F letter grade across Uptime, Latency, Jitter, DNS Speed, Download Speed, "
            "Device Safety, STP Health, and Broadcast Storm Level."
        )
        info.setWordWrap(True)
        _s.themed_ss(info, "color:{TEXT_SECONDARY};font-size:11px;padding:4px 0;")

        # Grade display
        grade_row = QHBoxLayout()
        self._bm_grade_label = QLabel("—")
        self._bm_grade_label.setFixedSize(90, 90)
        self._bm_grade_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _s.themed_ss(self._bm_grade_label, "font-size:40px; font-weight:bold; border-radius:45px; "
            "background:{BG_CARD}; border:3px solid {BORDER}; color:{TEXT_PRIMARY};")
        self._bm_score_label = QLabel("Score: —")
        _s.themed_ss(self._bm_score_label, "color:{TEXT_PRIMARY}; font-size:16px; font-weight:bold;")
        self._bm_verdict_label = QLabel("Click Grade My Network to score your connection.")
        self._bm_verdict_label.setWordWrap(True)
        _s.themed_ss(self._bm_verdict_label, "color:{TEXT_SECONDARY}; font-size:11px; max-width:500px;")
        # G1 a/b — "Not measured (n)" list under the verdict, with a button per tool.
        from ui.widgets.grade_coverage_box import GradeCoverageBox
        self._bm_missing_box = GradeCoverageBox()
        self._bm_missing_box.navigate_to.connect(self._nav_rail_go_to)
        self._bm_missing_box.health_check_requested.connect(self._run_grade_health_check)
        self._bm_missing_box.speed_test_requested.connect(self._run_grade_speed_test)
        grade_text = QVBoxLayout()
        grade_text.addWidget(self._bm_score_label)
        grade_text.addWidget(self._bm_verdict_label)
        grade_text.addWidget(self._bm_missing_box)
        grade_row.addWidget(self._bm_grade_label)
        grade_row.addSpacing(16)
        grade_row.addLayout(grade_text)
        grade_row.addStretch()

        ctrl = QHBoxLayout()
        btn_grade = QPushButton("◎  Grade My Network")
        btn_grade.setObjectName("btnScan")
        btn_grade.setToolTip(_s.safe_tooltip("Score your network health across all available dimensions."))
        btn_grade.clicked.connect(self._run_benchmark)
        btn_isp = QPushButton("⊟  Network Health Report")
        btn_isp.setObjectName("btnNetRefresh")
        btn_isp.setToolTip(_s.safe_tooltip(
            "Export a Network Health Report — hop table, outages, grade — "
            "as HTML you can print to PDF and attach to an ISP support ticket."
        ))
        btn_isp.clicked.connect(self._export_isp_report)
        btn_isp_copy = QPushButton("◇  Copy ISP Complaint")
        btn_isp_copy.setObjectName("btnNetRefresh")
        btn_isp_copy.setToolTip(_s.safe_tooltip(
            "Copy a ready-to-email complaint script to your clipboard. "
            "Uses NetSentinel's own measurements — no manual steps required."
        ))
        btn_isp_copy.clicked.connect(self._copy_isp_complaint)
        btn_isp_reddit = QPushButton("◇  Copy as Reddit post")
        btn_isp_reddit.setObjectName("btnNetRefresh")
        btn_isp_reddit.setToolTip(_s.safe_tooltip(
            "Copy a sanitized, forum-ready Markdown post for r/HomeNetworking. "
            "Public IP omitted, private IPs masked — safe to paste publicly."
        ))
        btn_isp_reddit.clicked.connect(self._copy_isp_reddit_post)
        ctrl.addWidget(btn_grade)
        ctrl.addWidget(btn_isp)
        ctrl.addWidget(btn_isp_copy)
        ctrl.addWidget(btn_isp_reddit)
        ctrl.addStretch()

        # Quiet "your grade improved — share it" strip (Feature 3b), hidden until
        # a genuine improvement between the last two grade runs is detected.
        self._grade_share_card = self._build_grade_share_card()

        # Dimension breakdown table
        self._bm_table = _table(["Dimension", "Grade", "Your Value", "Ideal", "Verdict", "Fix Tip"])

        _cl.addWidget(info)
        _cl.addLayout(grade_row)
        _cl.addSpacing(6)
        _cl.addLayout(ctrl)
        _cl.addWidget(self._grade_share_card)
        _cl.addWidget(self._bm_table, 1)
        self._bm_stack.addWidget(_content_w)

        lay.addWidget(self._bm_stack, 1)
        return w

    def _build_grade_share_card(self) -> QWidget:
        """Quiet inline 'Share this result' strip for the benchmark tab.
        Hidden by default; shown by _show_grade_share_card() only when the
        network grade improves versus the previous run (Feature 3b)."""
        card = QFrame()
        card.setObjectName("gradeShareCard")
        _s.themed_ss(card, "QFrame#gradeShareCard {{ background:{BG_HOVER}; border:1px solid {ACCENT};"
            " border-radius:{CARD_RADIUS}; }}")
        row = QHBoxLayout(card)
        row.setContentsMargins(12, 6, 12, 6)
        row.setSpacing(10)

        self._grade_share_lbl = QLabel("Your grade improved — share it")
        _s.themed_ss(self._grade_share_lbl, "color:{TEXT_PRIMARY}; font-size:12px; font-weight:600; border:none;"
            " background:transparent;")
        row.addWidget(self._grade_share_lbl)
        row.addStretch()

        _btn_qss = (
            f"QPushButton {{ background:{_s.BG_CARD}; color:{_s.ACCENT};"
            f" border:1px solid {_s.ACCENT}; padding:4px 12px; font-size:11px;"
            f" border-radius:4px; }}"
            f"QPushButton:hover {{ background:{_s.ACCENT}; color:{_s.WHITE}; }}"
            f"QPushButton:pressed {{ background:{_s.ACCENT_DARK}; color:{_s.WHITE}; }}"
        )
        self._grade_share_img_btn = QPushButton("Copy as image")
        self._grade_share_img_btn.setStyleSheet(_s.qss_button(_btn_qss))
        self._grade_share_img_btn.clicked.connect(self._copy_grade_image)
        row.addWidget(self._grade_share_img_btn)

        self._grade_share_md_btn = QPushButton("Copy as Markdown")
        self._grade_share_md_btn.setStyleSheet(_s.qss_button(_btn_qss))
        self._grade_share_md_btn.clicked.connect(self._copy_isp_reddit_post)
        row.addWidget(self._grade_share_md_btn)

        card.hide()
        return card

    def _show_grade_share_card(self, prev_grade: str, new_grade: str) -> None:
        self._grade_share_lbl.setText(
            f"Your grade improved {prev_grade} → {new_grade} — share it"
        )
        self._grade_share_card.show()

    @pyqtSlot()
    def _copy_grade_image(self):
        """Copy the diagnostic grade card as an image to the clipboard."""
        try:
            from modules.diagnostic_card import build_card_data
            from ui.widgets.diagnostic_card_widget import render_card_widget
            from PyQt6.QtWidgets import QApplication
            card_data = build_card_data(
                self._last_benchmark_result, self._diag_result, self._store
            )
            widget = render_card_widget(card_data)
            widget.show()          # must be visible for grab() to paint correctly
            widget.hide()
            QApplication.clipboard().setPixmap(widget.grab())
            widget.deleteLater()
            from ui.widgets.toast import ToastManager
            ToastManager.show("Grade card copied as image", "success")
        except Exception as exc:
            show_error_dialog(self, exc, WE.COPY_GRADE_CARD)

    @pyqtSlot()
    def _run_grade_health_check(self):
        """G1 — the "Run Health Check" button in the Not-measured list. The Health Check
        (network_diagnostics) is the grade's source of DNS (and a latency fallback).
        It does not re-grade on its own: the status line says to grade again."""
        box = self._bm_missing_box
        worker = self._grade_diag_worker()
        box.set_status("")
        box.set_health_check_running(True)
        q = Qt.ConnectionType.QueuedConnection
        worker.result.connect(
            lambda _r: box.set_status("Health Check done — grade again to include it."), q)
        worker.error.connect(lambda e: show_worker_error(box.status_label, e, WE.DIAGNOSTICS), q)
        worker.error.connect(lambda _e: box.status_label.setVisible(True), q)
        worker.finished.connect(lambda: box.set_health_check_running(False), q)

    def _grade_diag_worker(self):
        """The Health Check worker already running, or a newly started one."""
        worker = getattr(self, "_diag_worker", None)
        try:
            already = worker is not None and worker.isRunning()
        except RuntimeError:
            already = False  # prior worker's C++ object already deleted (RULE-WIN13)
        if not already:
            self._start_diagnostics()
            worker = self._diag_worker
        return worker

    @pyqtSlot()
    def _run_grade_speed_test(self):
        """3a — the "Run Speed Test" button in the Not-measured list. Download Speed is
        graded only from a Speed Test of the last 7 days. It does not re-grade on its own:
        the status line says to grade again."""
        box = self._bm_missing_box
        box.set_status("")
        box.set_speed_test_running(True)

        def _done(_result) -> None:
            box.set_speed_test_running(False)
            box.set_status("Speed Test done — grade again to include it.")

        def _failed(msg) -> None:
            box.set_speed_test_running(False)
            show_worker_error(box.status_label, msg, WE.SPEED_TEST)
            box.status_label.setVisible(True)

        self._grade_speed_test(_done, _failed)

    def _grade_speed_test(self, on_done, on_failed) -> None:
        """Run a Speed Test without leaving the grade page; call back once, for this run.

        The Speed Test page owns the worker, the modem pause and the save to history; its
        test_completed / test_failed signals fire for every run, so the callbacks are
        disconnected after the first one fires."""
        page = self._speed_test_page

        def _disconnect() -> None:
            for sig, slot in ((page.test_completed, _ok), (page.test_failed, _bad)):
                try:
                    sig.disconnect(slot)
                except (TypeError, RuntimeError):
                    pass  # already disconnected, or the page is gone

        def _ok(result) -> None:
            _disconnect()
            on_done(result)

        def _bad(msg) -> None:
            _disconnect()
            on_failed(msg)

        page.test_completed.connect(_ok)
        page.test_failed.connect(_bad)
        page.start_test()

    def _grade_fix_with_speed_test(self, btn) -> None:
        """Download Speed's "Fix this →". The grade reads download speed only from a recent
        Speed Test: run one in place and show its state on the button (the Not-measured box
        that normally shows it is hidden once Download was measured)."""
        btn.setEnabled(False)
        btn.setText("Running Speed Test…")
        btn.setToolTip("")

        def _show(text: str, tip: str) -> None:
            try:
                btn.setText(text)
                btn.setToolTip(_s.safe_tooltip(tip))
                btn.setEnabled(True)
            except RuntimeError:
                pass  # a newer grade redrew the table; this button is gone

        def _done(_result) -> None:
            _show("Done — grade again", "Grade again to include the new download speed.")
            try:
                btn.clicked.disconnect()
                btn.clicked.connect(lambda _checked=False: self._run_benchmark())
            except RuntimeError:
                pass  # a newer grade redrew the table; this button is gone

        def _failed(msg) -> None:
            record_worker_error(WE.SPEED_TEST, msg)
            _show("Speed Test failed", worker_error_text(WE.SPEED_TEST, msg))

        self._grade_speed_test(_done, _failed)

    def _grade_download_evidence(self):
        """The newest successful Speed Test of the last 7 days, or None (Download is then
        listed as not measured). Never the Health Check's 2 MB probe."""
        import time as _time
        from modules.speed_drop_detector import EVIDENCE_MAX_AGE_DAYS, latest_download_evidence
        try:
            history = self._store.query_speed_test_history(hours=EVIDENCE_MAX_AGE_DAYS * 24.0)
        except Exception:
            logging.getLogger(__name__).debug("speed history unavailable for the grade",
                                              exc_info=True)
            return None  # Download is shown as not measured, never guessed
        return latest_download_evidence(history, _time.time())

    def _grade_download_reference(self, evidence):
        """What the graded Speed Test is compared with (3b): the plan speed from
        Settings → Internet plan, else the user's usual speed from the tests before it.
        None — fixed bands, and the verdict says there is no baseline yet."""
        if evidence is None:
            return None
        import time as _time
        from modules.speed_drop_detector import REFERENCE_MAX_AGE_DAYS, download_reference
        from ui.app_settings import get_plan_speed_mbps
        plan = get_plan_speed_mbps()
        try:
            history = self._store.query_speed_test_history(hours=REFERENCE_MAX_AGE_DAYS * 24.0)
        except Exception:
            logging.getLogger(__name__).debug("speed history unavailable for the reference",
                                              exc_info=True)
            history = []  # the plan alone can still be the reference
        return download_reference(history, _time.time(), plan_mbps=plan,
                                  exclude_ts=evidence.ts)

    @pyqtSlot()
    def _scan_and_grade(self):
        """Empty-state CTA: start a full scan then auto-grade when done."""
        self._pending_benchmark = self._scan_for_page(self._bm_stack, self._bm_verdict_label)

    @pyqtSlot()
    def _run_benchmark(self):
        self._bm_stack.setCurrentIndex(1)
        from PyQt6.QtGui import QColor
        try:
            from modules.network_benchmark import grade as bm_grade
            from workers.probe_check_worker import probe_reachability_hint_on as _bm_hint_on

            log_summary = None
            if self._logger_worker:
                try:
                    log_summary = self._logger_worker.get_summary()
                except Exception:
                    pass  # non-fatal — logger worker may be unavailable

            dl_evidence = self._grade_download_evidence()
            result = bm_grade(
                log_summary=log_summary,
                diag_result=self._diag_result,
                risk_assessments=getattr(self, "_risk_assessments", None),
                m2_result=self._m2_result,
                m3_result=self._m3_result,
                download_evidence=dl_evidence,
                download_reference=self._grade_download_reference(dl_evidence),
                # A test address this network blocks is not lost uptime (R2 deviation d).
                reachability_hint=_bm_hint_on(),
            )
            self._last_benchmark_result = result
            # V6 Sprint 1 — GRADE_REGRESSION: capture the prior grade before overwriting it.
            _prior_grade = None
            _prior_row = None
            try:
                # letter_only: an "N/A" (too few checks) is not a grade to fall from.
                _prior_row = self._store.query_last_grade(letter_only=True)
                _prior_grade = _prior_row.get("grade") if _prior_row else None
            except Exception:
                pass  # non-fatal
            try:
                record_grade(self._store, result.overall_grade, result.overall_score, result.overall_verdict)
            except Exception:
                pass  # non-fatal
            if self._alert_engine is not None:
                for a in self._alert_engine.evaluate_grade_check(
                    result.overall_grade, result.overall_score, result.overall_verdict, _prior_grade,
                ):
                    self._surface_alert_in_app(a)
                    self._home_page.on_alert(a)
                    try:
                        persist_alert(self._store, a)
                    except Exception:
                        pass  # non-fatal — persistence failure must not block grade display

            # Update grade circle
            grade_styles = {
                "A": (_s.GREEN,       _s.GRADE_A_BG),
                "B": (_s.GRADE_B_FG,  _s.GRADE_B_BG),
                "C": (_s.AMBER,       _s.GRADE_C_BG),
                "D": (_s.RED,         _s.GRADE_D_BG),
                "F": (_s.GRADE_F_FG,  _s.GRADE_F_BG),
                "N/A": (_s.TEXT_SECONDARY, _s.BG_CARD),
            }
            fg, bg = grade_styles.get(result.overall_grade, (_s.TEXT_SECONDARY, _s.BG_CARD))
            from ui.widgets.grade_coverage_box import grade_letter, score_line
            self._bm_grade_label.setText(grade_letter(result.overall_grade))
            self._bm_grade_label.setStyleSheet(
                f"font-size:40px; font-weight:bold; border-radius:45px; "
                f"background:{bg}; border:3px solid {fg}; color:{fg};"
            )
            _measured = len(getattr(result, "dimensions", []) or [])
            _total = getattr(result, "dimensions_total", 0) or _measured
            self._bm_score_label.setText(
                score_line(result.overall_grade, result.overall_score, _measured, _total))
            self._bm_score_label.setStyleSheet(f"color:{fg}; font-size:16px; font-weight:bold;")
            self._bm_verdict_label.setText(result.overall_verdict)
            self._bm_missing_box.set_skipped(getattr(result, "dimensions_skipped", []) or [])
            self._overview_page.on_grade(result.overall_grade, result.overall_score,
                                         coverage=(_measured, _total))
            self._home_page.on_grade(result.overall_grade, result.overall_score)
            self._home_page.on_grade_details(result.overall_grade, result.overall_score,
                                             getattr(result, "dimensions", []))
            if hasattr(self, "_monitor_overview_page"):
                self._monitor_overview_page.set_grade(result.overall_grade, result.overall_score)
                self._monitor_overview_page.set_grade_details(result.overall_grade,
                                                              result.overall_score,
                                                              getattr(result, "dimensions", []))
            QSettings("NetSentinel", "NetSentinel").setValue("grade/last_run", True)
            self._home_page.refresh_checklist()
            from modules.diagnostic_card import build_card_data
            self._overview_page.set_card_data(
                build_card_data(result, self._diag_result, self._store)
            )

            # Feature 3b — surface a quiet "share it" strip only on a genuine
            # score improvement between the last two grade runs. query_previous_grade()
            # runs AFTER record_grade above, so it returns the prior grade.
            try:
                # letter_only: N/A is stored with score 0, so an A after it is no "improvement".
                _prev = self._store.query_previous_grade(letter_only=True)
                _prev_score = float(_prev.get("score", 0.0) or 0.0) if _prev else None
                if _prev_score is not None and result.overall_score > _prev_score:
                    self._show_grade_share_card(_prev.get("grade", "?"), result.overall_grade)
                else:
                    self._grade_share_card.hide()
            except Exception:
                self._grade_share_card.hide()  # non-fatal — share prompt is optional

            if hasattr(self, "_tray_manager") and self._tray_manager:
                self._tray_manager.set_grade(result.overall_grade)

            _GRADE_FIX_TARGET = {
                "Connection Uptime":          "Availability History",
                "Average Latency":            "DNS & Stability",
                "Jitter (Call Quality)":      "DNS & Stability",
                "DNS Response Speed":         "DNS & Stability",
                "Network Device Safety":      "Device Risk Score",
                "Spanning Tree (STP) Health": "Rogue Bridge (STP)",
                "Broadcast Storm Level":      "Broadcast Storm",
            }
            # Populate dimension table
            self._bm_table.setRowCount(0)
            for d in result.dimensions:
                row = self._bm_table.rowCount()
                self._bm_table.insertRow(row)
                grade_color = {
                    "A": _s.GREEN, "B": _s.GRADE_B_FG, "C": _s.AMBER, "D": _s.RED, "F": _s.GRADE_F_FG
                }.get(d.grade, _s.TEXT_SECONDARY)
                for col, val in enumerate([
                    d.name, d.grade, d.value_label, d.ideal_label, d.verdict, d.tip
                ]):
                    item = QTableWidgetItem(str(val))
                    if col == 1:
                        item.setForeground(QColor(grade_color))
                    self._bm_table.setItem(row, col, item)
                if d.grade in ("D", "F"):
                    target = _GRADE_FIX_TARGET.get(d.name)
                    if target or d.name == "Download Speed":
                        fix_btn = QPushButton(f"Fix this →")
                        fix_btn.setFlat(True)
                        fix_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                        _s.themed_ss(fix_btn, "QPushButton{{color:{ACCENT};font-size:10px;background:transparent;"
                            "border:none;text-align:left;padding:0 4px;}}"
                            "QPushButton:hover{{color:{ACCENT_DARK};}}"
                            "QPushButton:pressed {{ background:{BG_HOVER}; color:{ACCENT}; }}")
                        if target:
                            fix_btn.clicked.connect(
                                lambda _checked, t=target: self._nav_rail_go_to(t)
                            )
                        else:   # read only from a recent Speed Test: run one in place
                            fix_btn.clicked.connect(
                                lambda _checked, b=fix_btn: self._grade_fix_with_speed_test(b)
                            )
                        self._bm_table.setCellWidget(row, 5, fix_btn)

            self._bm_table.resizeColumnsToContents()

        except Exception as exc:
            show_worker_error(self._bm_verdict_label, exc, WE.NETWORK_GRADE)
