"""
tabs_logger.py — _LoggerTabMixin: network logger tab builder + handlers + retention helpers.

Extracted from ui/tabs_diag.py (Sprint 15). Contains the Network Logger tab UI,
logger start/stop, log-entry handlers, live-challenge handlers, and the retention
helper methods that feed the Home page (suggestions strip, last-visit summary,
weekly digest).
"""
from __future__ import annotations

import time
import webbrowser
from dataclasses import replace

from PyQt6.QtCore import Qt, QSettings, QTimer, pyqtSlot
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from modules.app_health_catalogue import NETWORK_LOGGER
from modules.network_log_writer import format_uptime, merge_outages
from modules.internet_state import is_internet_host
from modules.app_paths import user_folder
from modules.probe_reachability import uptime_excluding_blocked
from ui.nav.labels import NavLabel as L
from ui.tabs_helpers import _make_card, _make_scroll_area, _table
from ui import styles as _s
from ui import worker_error_catalogue as WE
from ui.error_display import record_worker_error, show_worker_error, worker_error_text


_LOAD_LOG = "⊕  Load && Analyse"
_LIVE_LOG = "⊕  Show Live Log"


class _LoggerTabMixin:
    """Mixin providing the Network Logger tab builder + all logger event handlers.

    Extracted from ui/tabs_diag.py (Sprint 15).
    _DiagTabsMixin inherits from this mixin.
    """

    # ── Logger tab ────────────────────────────────────────────────────────────

    def _build_logger_tab(self) -> QWidget:
        from PyQt6.QtWidgets import QTextEdit
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        _qs = QSettings("NetSentinel", "NetSentinel")

        # ── Page header ───────────────────────────────────────────────────────
        title = QLabel("Network Logger")
        title.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
        _s.themed_ss(title, "color:{TEXT_PRIMARY}; font-size:18px; font-weight:bold;"
            "background:transparent; border:none;")
        lay.addWidget(title)

        # ── Log Sources card ──────────────────────────────────────────────────
        src_card, src_body = _make_card("Log Sources")
        src_body.setContentsMargins(12, 8, 12, 10)   # controls clear of the card's edge
        src_body.setSpacing(6)

        def _section_lbl(text: str) -> QLabel:
            lbl = QLabel(text.upper())
            _s.themed_ss(lbl, "color:{TEXT_MUTED}; font-size:9px; font-weight:bold;"
                "letter-spacing:0.8px; background:transparent; border:none;")
            return lbl

        def _chk(text: str, tooltip: str = "") -> QCheckBox:
            c = QCheckBox(text)
            _s.themed_ss(c, "color:{TEXT_PRIMARY}; font-size:11px;")
            if tooltip:
                c.setToolTip(_s.safe_tooltip(tooltip))
            return c

        def _spin(lo: int, hi: int, val: int, suffix: str, w: int = _s.SPINBOX_WIDTH_WITH_SUFFIX) -> QSpinBox:
            s = QSpinBox()
            s.setRange(lo, hi)
            s.setValue(val)
            s.setSuffix(suffix)
            s.setFixedWidth(w)
            # background-color/color/font-size ONLY -- border/border-radius/padding
            # on QSpinBox desyncs the internal QLineEdit from the native +/- button
            # geometry under the windows11 style and makes the buttons unclickable
            # (see the mechanism comment above style_spinbox() in ui/styles.py).
            # BG_DARK (not BG_CARD) so the field reads as recessed against this
            # card's own BG_CARD background now that there's no border to define it.
            _s.themed_ss(s, "QSpinBox {{ background:{BG_DARK}; font-size:11px; color:{TEXT_PRIMARY}; }}"
                "QSpinBox:disabled {{ color:{TEXT_MUTED}; }}")
            _s.style_spinbox(s)
            return s

        # ── Active Pollers ────────────────────────────────────────────────────
        src_body.addWidget(_section_lbl("Active Pollers"))

        # Ping RTT row
        ping_row = QHBoxLayout()
        ping_row.setSpacing(6)
        ping_lbl = QLabel("Ping RTT")
        _s.themed_ss(ping_lbl, "color:{TEXT_PRIMARY}; font-size:11px; font-weight:600;")
        ping_lbl.setToolTip(_s.safe_tooltip("RTT — Round-Trip Time: how long a packet takes to travel to a host and back, measured in milliseconds."))
        int_lbl = QLabel("Interval:")
        _s.themed_ss(int_lbl, "color:{TEXT_SECONDARY}; font-size:11px;")
        self._log_interval = _spin(5, 3600, _qs.value("logger/interval_s", 60, type=int), " s")
        self._log_interval.setToolTip(_s.safe_tooltip("How often to ping each host"))
        self._log_interval.valueChanged.connect(
            lambda v: QSettings("NetSentinel", "NetSentinel").setValue("logger/interval_s", v)
        )
        ping_row.addWidget(ping_lbl)
        ping_row.addSpacing(8)
        ping_row.addWidget(int_lbl)
        ping_row.addWidget(self._log_interval)
        ping_row.addStretch()
        src_body.addLayout(ping_row)

        # Ping optional sub-measurements
        opt_row = QHBoxLayout()
        opt_row.setSpacing(12)
        opt_row.setContentsMargins(0, 0, 0, 0)
        self._log_chk_jitter = _chk("Jitter  (3× ping)", "Measure RTT variance — adds 2 extra pings per cycle")
        self._log_chk_dns    = _chk("DNS latency",       "Time a DNS lookup each cycle")
        self._log_chk_http   = _chk("HTTP check",        "Check HTTP reachability each cycle")
        self._log_chk_tcp    = _chk("TCP connect",
                                    "Open a connection to 3 websites each cycle — catches 'ping OK "
                                    "but nothing loads' (lost SYNs beyond the router)")
        self._log_chk_tcp   .setChecked(_qs.value("logger/chk_tcp",    False, type=bool))
        self._log_chk_tcp.toggled.connect(
            lambda v: QSettings("NetSentinel", "NetSentinel").setValue("logger/chk_tcp", v))
        self._log_chk_jitter.setChecked(_qs.value("logger/chk_jitter", False, type=bool))
        self._log_chk_dns   .setChecked(_qs.value("logger/chk_dns",    False, type=bool))
        self._log_chk_http  .setChecked(_qs.value("logger/chk_http",   False, type=bool))
        self._log_chk_jitter.toggled.connect(
            lambda v: QSettings("NetSentinel", "NetSentinel").setValue("logger/chk_jitter", v))
        self._log_chk_dns.toggled.connect(
            lambda v: QSettings("NetSentinel", "NetSentinel").setValue("logger/chk_dns", v))
        self._log_chk_http.toggled.connect(
            lambda v: QSettings("NetSentinel", "NetSentinel").setValue("logger/chk_http", v))
        opt_row.addSpacing(16)
        for c in (self._log_chk_jitter, self._log_chk_dns, self._log_chk_http, self._log_chk_tcp):
            opt_row.addWidget(c)
        opt_row.addStretch()
        src_body.addLayout(opt_row)

        src_body.addSpacing(4)

        # 5G Modem row
        modem_row = QHBoxLayout()
        modem_row.setSpacing(6)
        self._log_chk_modem = _chk(
            "5G Modem signal",
            "Log modem signal metrics (RSRP, SINR, band…) to the database at the set interval.\n"
            "Needs the login of the modem, saved on its card under Hardware."
        )
        self._log_chk_modem.setChecked(_qs.value("logging/modem_enabled", False, type=bool))
        modem_int_lbl = QLabel("Log every:")
        _s.themed_ss(modem_int_lbl, "color:{TEXT_SECONDARY}; font-size:11px;")
        self._log_modem_interval = _spin(
            1, 60, _qs.value("logging/modem_interval_min", 5, type=int), " min"
        )
        self._log_modem_interval.setEnabled(self._log_chk_modem.isChecked())
        self._log_modem_interval.setToolTip(_s.safe_tooltip("How often to write modem signal data to the database"))
        self._log_chk_modem.toggled.connect(
            lambda v: (
                QSettings("NetSentinel", "NetSentinel").setValue("logging/modem_enabled", v),
                self._log_modem_interval.setEnabled(v),
            )
        )
        self._log_modem_interval.valueChanged.connect(
            lambda v: QSettings("NetSentinel", "NetSentinel").setValue("logging/modem_interval_min", v)
        )
        modem_row.addWidget(self._log_chk_modem)
        modem_row.addSpacing(8)
        modem_row.addWidget(modem_int_lbl)
        modem_row.addWidget(self._log_modem_interval)
        modem_row.addStretch()
        src_body.addLayout(modem_row)

        # Mesh row
        mesh_row = QHBoxLayout()
        mesh_row.setSpacing(6)
        self._log_chk_mesh = _chk(
            "Mesh router status",
            "Log mesh node status (online count, worst RSSI…) to the database at the set interval.\n"
            "Requires Deco credentials saved on the Hardware Integration page."
        )
        self._log_chk_mesh.setChecked(_qs.value("logging/mesh_enabled", False, type=bool))
        mesh_int_lbl = QLabel("Log every:")
        _s.themed_ss(mesh_int_lbl, "color:{TEXT_SECONDARY}; font-size:11px;")
        self._log_mesh_interval = _spin(
            1, 60, _qs.value("logging/mesh_interval_min", 5, type=int), " min"
        )
        self._log_mesh_interval.setEnabled(self._log_chk_mesh.isChecked())
        self._log_mesh_interval.setToolTip(_s.safe_tooltip("How often to write mesh status data to the database"))
        self._log_chk_mesh.toggled.connect(
            lambda v: (
                QSettings("NetSentinel", "NetSentinel").setValue("logging/mesh_enabled", v),
                self._log_mesh_interval.setEnabled(v),
            )
        )
        self._log_mesh_interval.valueChanged.connect(
            lambda v: QSettings("NetSentinel", "NetSentinel").setValue("logging/mesh_interval_min", v)
        )
        mesh_row.addWidget(self._log_chk_mesh)
        mesh_row.addSpacing(8)
        mesh_row.addWidget(mesh_int_lbl)
        mesh_row.addWidget(self._log_mesh_interval)
        mesh_row.addStretch()
        src_body.addLayout(mesh_row)

        src_body.addSpacing(6)

        # ── Passive Listeners ─────────────────────────────────────────────────
        src_body.addWidget(_section_lbl("Passive Listeners"))

        passive_row = QHBoxLayout()
        passive_row.setSpacing(16)
        self._log_chk_arp = _chk(
            "ARP watch",
            "Flag new or changed ARP entries — new devices, MAC changes, possible spoofing."
        )
        self._log_chk_arp.setChecked(_qs.value("logger/chk_arp", False, type=bool))
        self._log_chk_arp.toggled.connect(
            lambda v: QSettings("NetSentinel", "NetSentinel").setValue("logger/chk_arp", v)
        )
        self._log_chk_syslog = _chk(
            "Syslog receiver",
            "Listen for syslog messages (UDP 514) from routers and other devices."
        )
        self._log_chk_syslog.setChecked(_qs.value("logging/syslog_enabled", True, type=bool))
        self._log_chk_syslog.toggled.connect(
            lambda v: QSettings("NetSentinel", "NetSentinel").setValue("logging/syslog_enabled", v)
        )
        self._log_chk_snmp = _chk(
            "SNMP trap receiver",
            "Listen for SNMPv1/v2c traps (UDP 162) from managed devices."
        )
        self._log_chk_snmp.setChecked(_qs.value("logging/snmp_enabled", True, type=bool))
        self._log_chk_snmp.toggled.connect(
            lambda v: QSettings("NetSentinel", "NetSentinel").setValue("logging/snmp_enabled", v)
        )
        for c in (self._log_chk_arp, self._log_chk_syslog, self._log_chk_snmp):
            passive_row.addWidget(c)
        passive_row.addStretch()
        src_body.addLayout(passive_row)

        lay.addWidget(src_card)

        # ── Logger controls row ───────────────────────────────────────────────
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(6)

        self._btn_log_start = QPushButton("▶  Start Logger")
        self._btn_log_start.setObjectName("btnDiag")
        self._btn_log_start.setFixedHeight(34)
        self._btn_log_start.clicked.connect(self._toggle_logger)

        self._btn_log_open = QPushButton("Open Log File")
        self._btn_log_open.setFixedHeight(34)
        self._btn_log_open.setEnabled(False)
        self._btn_log_open.clicked.connect(self._open_log_file)

        self._btn_log_analyse = QPushButton(_LOAD_LOG)
        self._btn_log_analyse.setFixedHeight(34)
        self._btn_log_analyse.clicked.connect(self._on_log_analyse_clicked)
        self._log_file_shown = False        # a loaded file is on the page, not the running log
        self._log_numbers_timer = QTimer(self)
        self._log_numbers_timer.setSingleShot(True)
        self._log_numbers_timer.setInterval(1000)
        self._log_numbers_timer.timeout.connect(self._refresh_log_numbers)

        self._btn_log_chart = QPushButton("◎  View Chart")
        self._btn_log_chart.setFixedHeight(34)
        self._btn_log_chart.setEnabled(False)
        self._btn_log_chart.setToolTip(_s.safe_tooltip("Render loaded log as RTT chart (opens interactive window)"))
        self._btn_log_chart.clicked.connect(self._view_log_chart)

        rot_lbl = QLabel("Rotate file:")
        _s.themed_ss(rot_lbl, "color:{TEXT_SECONDARY}; font-size:11px;")
        self._log_rotation = QComboBox()
        self._log_rotation.addItems(["Off", "1 hour", "6 hours", "12 hours", "24 hours"])
        self._log_rotation.setFixedWidth(110)
        self._log_rotation.setToolTip(_s.safe_tooltip(
            "Start a new CSV file after this interval — keeps files to a manageable size.\n"
            "12 h is best practice."
        ))
        _rot_vals = [0, 1, 6, 12, 24]
        self._log_rotation_vals = _rot_vals
        _saved_rot = _qs.value("logger/rotation_hours", 12, type=int)
        self._log_rotation.setCurrentIndex(
            _rot_vals.index(_saved_rot) if _saved_rot in _rot_vals else 3
        )
        self._log_rotation.currentIndexChanged.connect(
            lambda i, v=_rot_vals: QSettings("NetSentinel", "NetSentinel").setValue(
                "logger/rotation_hours", v[i]
            )
        )

        self._log_chk_autostart = QCheckBox("Auto-start on launch")
        _s.themed_ss(self._log_chk_autostart, "color:{TEXT_PRIMARY}; font-size:11px; font-weight:600;")
        self._log_chk_autostart.setToolTip(_s.safe_tooltip(
            "Logger will start immediately each time the app launches — no manual step required."
        ))
        self._log_chk_autostart.setChecked(_qs.value("logger/auto_start", False, type=bool))
        self._log_chk_autostart.toggled.connect(
            lambda v: QSettings("NetSentinel", "NetSentinel").setValue("logger/auto_start", v)
        )

        ctrl_row.addWidget(self._btn_log_start)
        ctrl_row.addWidget(self._btn_log_open)
        ctrl_row.addWidget(self._btn_log_analyse)
        ctrl_row.addWidget(self._btn_log_chart)
        ctrl_row.addSpacing(12)
        ctrl_row.addWidget(rot_lbl)
        ctrl_row.addWidget(self._log_rotation)
        ctrl_row.addSpacing(12)
        ctrl_row.addWidget(self._log_chk_autostart)
        ctrl_row.addStretch()
        lay.addLayout(ctrl_row)

        # ── Status + summary stats ────────────────────────────────────────────
        self._log_status_lbl = QLabel(
            "Logger not running.  Start it, then leave the app running in the background."
        )
        self._log_status_lbl.setWordWrap(True)      # LogState can need two lines
        _s.themed_ss(self._log_status_lbl, "color:{TEXT_SECONDARY}; font-size:11px;")
        lay.addWidget(self._log_status_lbl)

        stats_row = QHBoxLayout()
        self._log_stat_total   = self._stat_label("Total Pings", "—")
        self._log_stat_uptime  = self._stat_label("Uptime", "—")
        self._log_stat_avgrtt  = self._stat_label("Avg RTT", "—")
        self._log_stat_outages = self._stat_label("Outages", "—")
        for s in (self._log_stat_total, self._log_stat_uptime,
                  self._log_stat_avgrtt, self._log_stat_outages):
            stats_row.addWidget(s)
        stats_row.addStretch()
        lay.addLayout(stats_row)

        # ── Log analysis results panel ────────────────────────────────────────
        analysis_lbl = QLabel("  Log Analysis:")
        _s.themed_ss(analysis_lbl, "color:{TEXT_SECONDARY}; font-size:11px; padding-top:4px;")
        lay.addWidget(analysis_lbl)
        self._log_analysis_box = QTextEdit()
        self._log_analysis_box.setReadOnly(True)
        self._log_analysis_box.setMaximumHeight(160)
        _s.themed_ss(self._log_analysis_box, "background:{BG_CARD}; color:{TEXT_PRIMARY}; font-size:11px;"
            "border:1px solid {BORDER}; border-radius:{CARD_RADIUS}; padding:6px;")
        self._log_analysis_box.setPlaceholderText(
            "Load a log file to see automatic diagnostic findings here."
        )
        lay.addWidget(self._log_analysis_box)

        # ── Outage summary ────────────────────────────────────────────────────
        outage_lbl = QLabel("  Detected Outages:")
        _s.themed_ss(outage_lbl, "color:{TEXT_SECONDARY}; font-size:11px;")
        lay.addWidget(outage_lbl)
        self._log_outage_table = _table([
            "Host", "Outage Start", "Outage End", "Duration (s)", "Consecutive Fails"
        ])
        self._log_outage_table.setMaximumHeight(160)
        for _col, _w in ((1, 130), (2, 130), (3, 110)):
            self._log_outage_table.setColumnWidth(_col, _w)
        lay.addWidget(self._log_outage_table)

        # ── Live ping log ─────────────────────────────────────────────────────
        live_lbl = QLabel("  Live log (most recent pings):")
        _s.themed_ss(live_lbl, "color:{TEXT_SECONDARY}; font-size:11px;")
        lay.addWidget(live_lbl)
        self._log_live_table = _table([
            "Timestamp", "Host", "RTT (ms)", "Jitter", "DNS (ms)", "HTTP", "ARP Event", "Status"
        ])
        self._log_live_table.setColumnWidth(0, 155)
        self._log_live_table.setColumnWidth(1, 120)
        self._log_live_table.setColumnWidth(2, 70)
        self._log_live_table.setColumnWidth(3, 65)
        self._log_live_table.setColumnWidth(4, 70)
        self._log_live_table.setColumnWidth(5, 50)
        self._log_live_table.setColumnWidth(6, 180)
        _llt_hdr = self._log_live_table.horizontalHeader()
        _llt_hdr.model().setHeaderData(2, Qt.Orientation.Horizontal, "Round-Trip Time — how long a ping takes (lower is better).", Qt.ItemDataRole.ToolTipRole)
        _llt_hdr.model().setHeaderData(3, Qt.Orientation.Horizontal, "Jitter — variation in latency; high jitter causes choppy audio/video calls.", Qt.ItemDataRole.ToolTipRole)
        _llt_hdr.model().setHeaderData(6, Qt.Orientation.Horizontal, "ARP Event — changes to the hardware-address table; a new entry may indicate an unknown device.", Qt.ItemDataRole.ToolTipRole)
        lay.addWidget(self._log_live_table, 1)

        # Scrolls rather than squashing its controls when the page is short (Tips open).
        return _make_scroll_area(w)

    # ── Logger handlers ───────────────────────────────────────────────────────

    @pyqtSlot()
    def _toggle_logger(self, *, announce: bool = True):
        """announce=False: an automatic start; nobody asked, so nothing to confirm."""
        import time as _time
        if self._logger_worker and self._logger_worker.isRunning():
            # Stop
            self._logger_worker.stop_logger()
            self._logger_is_off()
            self._log_status_lbl.setText("Logger stopped.")
            self._nav_set_scan_state(L.NETWORK_LOGGER, "fresh", ts=_time.time())
            from ui.widgets.toast import ToastManager
            ToastManager.show("Network Logger stopped", "info")
        else:
            # Start
            from workers.scan_worker import LoggerWorker
            interval = self._log_interval.value()
            rotation_h = self._log_rotation_vals[self._log_rotation.currentIndex()]
            self._logger_worker = LoggerWorker(
                interval_s=interval,
                enable_jitter=self._log_chk_jitter.isChecked(),
                enable_dns=self._log_chk_dns.isChecked(),
                enable_http=self._log_chk_http.isChecked(),
                enable_arp=self._log_chk_arp.isChecked(),
                enable_tcp=self._log_chk_tcp.isChecked(),
                rotation_hours=rotation_h,
            )
            self._logger_start_ts = _time.time()
            self._logger_worker.entry_received.connect(self._on_log_entry)
            self._logger_worker.dns_sample.connect(self._on_dns_sample)
            self._logger_worker.status.connect(self._log_status_lbl.setText)
            self._logger_worker.rotated.connect(self._on_log_rotate)
            self._logger_worker.state_changed.connect(self._on_logger_state)
            self._logger_worker.error.connect(self._on_logger_error, Qt.ConnectionType.QueuedConnection)
            self._logger_worker.start()
            self._btn_log_start.setText("⏹  Stop Logger")
            self._btn_log_open.setEnabled(False)
            self._log_file_shown = False        # the running log is on the page again
            self._btn_log_analyse.setText(_LOAD_LOG)
            self._log_live_table.setRowCount(0)
            self._log_outage_table.setRowCount(0)
            self._home_page.set_monitoring_status(True, "", 0)
            if hasattr(self, "_monitor_overview_page"):
                self._monitor_overview_page.set_logger_running(True)
            self._nav_set_scan_state(L.NETWORK_LOGGER, "running", ts=_time.time())
            # Mark logger as ever-started (used by Getting Started checklist and Diagnosis page)
            _qs2 = QSettings("NetSentinel", "NetSentinel")
            _qs2.setValue("logger_started_once", True)
            if not announce:
                return
            from ui.widgets.toast import ToastManager
            if not _qs2.value("logger/first_start_prompted", False, type=bool):
                _qs2.setValue("logger/first_start_prompted", True)
                ToastManager.show(
                    "Network Logger started — data appears in Network Logger.", "success"
                )
            else:
                ToastManager.show("Network Logger started", "success")

    def _logger_is_off(self) -> None:
        """Whoever ended it: every button and page says that it does not run."""
        self._btn_log_start.setText("▶  Start Logger")
        self._btn_log_analyse.setText(_LOAD_LOG)
        self._btn_log_open.setEnabled(True)
        self._home_page.set_monitoring_status(False)
        if hasattr(self, "_monitor_overview_page"):
            self._monitor_overview_page.set_logger_running(False)
        health = getattr(self, "_app_health", None)
        if health is not None:
            health.report_ok(NETWORK_LOGGER.key)

    @pyqtSlot(str)
    def _on_logger_error(self, error: str) -> None:
        """It ended although nobody stopped it, or never began (RULE-SURF1)."""
        self._logger_is_off()
        show_worker_error(self._log_status_lbl, error, WE.NETWORK_LOGGER)
        self._nav_set_scan_state(L.NETWORK_LOGGER, "error", error=error)

    @pyqtSlot(object)
    def _on_logger_state(self, state) -> None:
        """A log that is open in Excel needs a line on this page and no more. When nothing is
        recorded, Home says so too."""
        self._log_status_lbl.setText(state.text())
        if state.ended:
            return
        registry = getattr(self, "_scan_registry", None) or {}
        now = "error" if state.not_recording else "running"
        if now != registry.get(L.NETWORK_LOGGER, {}).get("state"):
            self._nav_set_scan_state(L.NETWORK_LOGGER, now, error=state.text() if state.not_recording else None)
        health = getattr(self, "_app_health", None)      # attached by app.py after the window is built
        if health is None:
            return
        if state.not_recording:
            health.report_failure(replace(NETWORK_LOGGER, why=state.cause()), detail=repr(state.error))
        else:
            health.report_ok(NETWORK_LOGGER.key)

    def _offer_logger_restart(self, _settings=None) -> None:
        """After a Probe Targets save: a running logger keeps its old targets until restarted.

        No automatic restart (audit A1): it would start a new log file mid-session.
        """
        if not (self._logger_worker and self._logger_worker.isRunning()):
            return
        from ui.widgets.toast import ToastManager
        ToastManager.show(
            "The Network Logger is still testing the previous probe targets. "
            "Restart it to use the new ones.",
            "action", action_label="Restart logger", action_callback=self._restart_logger,
        )

    def _restart_logger(self) -> None:
        if self._logger_worker and self._logger_worker.isRunning():
            self._toggle_logger()                 # stop
            self._logger_worker.wait(3000)        # run() returns once the stop event is set
        if not (self._logger_worker and self._logger_worker.isRunning()):
            self._toggle_logger()                 # start with the saved targets

    @pyqtSlot(object)
    def _on_log_entry(self, entry):
        """Called from LoggerWorker for each new ping result."""
        self._note_ping(entry.host, entry.status)
        self._refresh_pulse_bar()
        if hasattr(self, "_log_hub_page"):
            self._log_hub_page.add_log_entry(entry)
        if not self._log_file_shown:
            self._add_log_row(entry)
        self._log_numbers_timer.start()     # once after each round, not once for each ping

    @pyqtSlot(object)
    def _on_live_challenge(self, scenario) -> None:
        """Show amber banner on Home and store scenario for Lab Mode injection."""
        if getattr(scenario, "id", "") == "live_connectivity_fail":
            # Three lost pings are one lost round. If it is an outage, the verdict says so
            # while it lasts, and Home keeps a note once it is over (_internet_changed).
            return
        self._pending_live_scenario = scenario
        if hasattr(self, "_home_page"):
            self._home_page.on_live_challenge(scenario)

    def _on_investigate_live(self) -> None:
        """Act on the Home banner's pending Network Logger event.

        Repeated failed checks open What's Wrong? on "My connection keeps
        dropping" — the connection watch is the tool for that. Every other event
        opens Lab Mode with its live challenge."""
        scenario = self._pending_live_scenario
        self._pending_live_scenario = None
        if scenario is None:
            return
        if getattr(scenario, "id", "") == "live_connectivity_fail":
            self._on_diagnose_symptom("dropping")
            return
        self._nav_rail_go_to(L.LAB_MODE)
        if hasattr(self, "_lab_mode_page"):
            self._lab_mode_page.inject_live_challenge(scenario)

    @pyqtSlot(object)
    def _on_animate_log_entry(self, entry) -> None:
        """Navigate to Protocol Visualizer and pre-load the protocol for this log entry."""
        self._nav_rail_go_to(L.PROTOCOL_VISUALIZER)
        if hasattr(self, "_protocol_viz_page"):
            self._protocol_viz_page.load_from_event(entry)

    def _refresh_log_numbers(self) -> None:
        """A round of pings is complete: bring the page and Home up to date."""
        summary = self._logger_worker.get_summary() if self._logger_worker else None
        if not summary:
            return
        if not self._log_file_shown:
            self._show_log_numbers(summary)
        elapsed_s = int(time.time() - getattr(self, "_logger_start_ts", time.time()))
        h, m = divmod(elapsed_s // 60, 60)
        elapsed = (f"{h} h {m} m" if h else f"{m} m") if elapsed_s >= 60 else ""
        outages = len(merge_outages(uptime_excluding_blocked(summary).outages))
        self._home_page.set_monitoring_status(True, elapsed, outages)

    def _show_log_numbers(self, summary) -> int:
        """The numbers, the outages and the chart of a running or a loaded log. Returns how
        many outages there were. A test address this network blocks is no outage."""
        view = uptime_excluding_blocked(summary)
        outages = len(merge_outages(view.outages))
        self._update_stat(self._log_stat_total, str(view.total_pings))
        self._update_stat(self._log_stat_uptime, format_uptime(view.uptime_pct),
                          _s.GREEN if view.uptime_pct >= 99
                          else (_s.AMBER if view.uptime_pct >= 95 else _s.RED))
        self._update_stat(self._log_stat_avgrtt,
                          f"{summary.avg_rtt_ms:.0f} ms" if summary.avg_rtt_ms > 0 else "—")
        self._update_stat(self._log_stat_outages, str(outages), _s.RED if outages else _s.GREEN)
        self._log_outage_table.setRowCount(0)
        for o in view.outages:
            row = self._log_outage_table.rowCount()
            self._log_outage_table.insertRow(row)
            for col, val in enumerate([
                o.host, o.start, o.end, f"{o.duration_s:.0f}", str(o.consecutive_fails)
            ]):
                item = QTableWidgetItem(str(val))
                item.setForeground(QColor(_s.AMBER if o.duration_s < 300 else _s.RED))
                self._log_outage_table.setItem(row, col, item)
        self._log_chart_summary = summary
        self._btn_log_chart.setEnabled(True)
        return outages

    def _add_log_row(self, entry, row: int = 0) -> None:
        """One ping in the live log, newest first; the newest 500 stay."""
        self._log_live_table.insertRow(row)
        for col, val in enumerate([
            entry.timestamp, entry.host,
            f"{entry.rtt_ms:.0f}" if entry.rtt_ms >= 0 else "—",
            f"{entry.jitter_ms:.0f}" if entry.jitter_ms >= 0 else "",
            f"{entry.dns_ms:.0f}" if entry.dns_ms >= 0 else "",
            str(entry.http_status) if entry.http_status >= 0 else "",
            entry.arp_event or "", entry.status,
        ]):
            item = QTableWidgetItem(str(val))
            colour = _s.TEXT_PRIMARY
            if col == 7:
                colour = {"OK": _s.GREEN, "SLOW": _s.AMBER, "FAIL": _s.RED}.get(
                    entry.status, _s.TEXT_SECONDARY)
            elif col == 6 and val:
                colour = _s.AMBER
            item.setForeground(QColor(colour))
            self._log_live_table.setItem(row, col, item)
        if self._log_live_table.rowCount() > 500:
            self._log_live_table.setRowCount(500)

    def _show_live_log(self) -> None:
        """Back from a loaded file to the log that is being written now."""
        self._log_file_shown = False
        self._btn_log_analyse.setText(_LOAD_LOG)
        self._log_live_table.setRowCount(0)
        self._log_analysis_box.clear()
        summary = self._logger_worker.get_summary() if self._logger_worker else None
        if summary:
            for entry in summary.entries[-500:]:
                self._add_log_row(entry)
            self._show_log_numbers(summary)
        self._log_status_lbl.setText("Showing the log that is being written now.")

    @pyqtSlot(str, int)
    def _on_log_rotate(self, filename: str, segment: int):
        """Called when NetworkLogger starts a new CSV segment."""
        self._log_status_lbl.setText(
            f"Segment {segment} started — now logging to {filename}"
        )

    def _open_log_file(self):
        """Open the log CSV in the default text editor / Excel."""
        if self._logger_worker and self._logger_worker.log_file:
            path = self._logger_worker.log_file
            if path.exists():
                webbrowser.open(path.as_uri())

    # ── Retention helpers ─────────────────────────────────────────────────────

    def _compute_suggestions(self) -> None:
        """Build a SuggestionContext from live state and push engine output
        to the home page. Rule logic lives in modules/suggestion_engine.py —
        this method only assembles plain-value context (QSettings/store/self
        reads stay here so the engine itself needs no QSettings/store/Qt)."""
        if not hasattr(self, "_home_page"):
            return
        import time as _time
        from modules.suggestion_engine import (
            SuggestionContext,
            compute_suggestions,
        )

        qs = QSettings("NetSentinel", "NetSentinel")

        m1 = getattr(self, "_m1_result", None)
        high_risk_count = m1.get("high_risk_count", 0) if m1 else 0
        risk_assessments_available = bool(getattr(self, "_risk_assessments", None))
        unknown_device_count = 0
        if m1:
            for d in m1.get("devices", []):
                dtype = d.device_type if not isinstance(d, dict) else d.get("device_type", "")
                if (dtype or "").strip().lower() in ("", "unknown", "unknown device"):
                    unknown_device_count += 1

        stale_security_tools: list = []
        _registry: dict = getattr(self, "_scan_registry", {})
        if _registry:
            _key_tools = ("Port Scan (TCP)", "Exposed to Internet")
            stale_security_tools = [
                lbl for lbl in _key_tools if _registry.get(lbl, {}).get("state") == "stale"
            ]

        pr = getattr(self, "_last_portscan_result", None)
        open_port_count = len(pr.open_ports) if pr is not None and getattr(pr, "open_ports", None) else 0

        dns_grade = None
        dns_value_label = ""
        bm = getattr(self, "_last_benchmark_result", None)
        if bm is not None:
            for dim in getattr(bm, "dimensions", []) or []:
                if getattr(dim, "name", "") == "DNS Response Speed":
                    dns_grade = getattr(dim, "grade", "")
                    dns_value_label = getattr(dim, "value_label", "")
                    break

        store_available = self._store is not None
        days_since_speed_test = None
        open_cve_count = 0
        cert_expiring_host = None
        cert_expiring_days = None
        trend_alert_host = None
        trend_alert_message = None
        grade_prev = None
        grade_current = None

        if store_available:
            try:
                rows = self._store.query_speed_test_history(hours=24 * 365 * 5, limit=1)
                if rows:
                    days_since_speed_test = (_time.time() - rows[0].ts) / 86400.0
            except Exception:
                pass  # non-fatal

            try:
                open_cve_count = len(self._store.list_cve_lifecycles(state_filter="Open"))
            except Exception:
                pass  # non-fatal

            try:
                soonest = None
                for c in self._store.query_cert_status(hours=168):
                    if c.error or c.is_expired or c.days_remaining is None:
                        continue
                    if soonest is None or c.days_remaining < soonest.days_remaining:
                        soonest = c
                if soonest is not None:
                    cert_expiring_host = f"{soonest.host}:{soonest.port}"
                    cert_expiring_days = soonest.days_remaining
            except Exception:
                pass  # non-fatal

            try:
                trend_alerts = self._store.get_unacked_alerts(rule_types=["TREND_FORECAST"])
                if trend_alerts:
                    latest = trend_alerts[-1]  # get_unacked_alerts orders ts ASC
                    trend_alert_host = latest.get("host")
                    trend_alert_message = latest.get("message")
            except Exception:
                pass  # non-fatal

            try:
                # letter_only: an "N/A" (too few checks) is no grade to have dropped to.
                last_grade = self._store.query_last_grade(letter_only=True)
                prev_grade = self._store.query_previous_grade(letter_only=True)
                if last_grade and prev_grade:
                    grade_current = last_grade.get("grade")
                    grade_prev = prev_grade.get("grade")
            except Exception:
                pass  # non-fatal

        from ui.pages.security_overview_page import any_security_check_ran
        speed_drop = getattr(self, "_pending_speed_drop", None) or {}
        ctx = SuggestionContext(
            has_scan_result=bool(m1),
            security_any_scan_done=any_security_check_ran(_registry),
            stale_security_tools=stale_security_tools,
            high_risk_count=high_risk_count,
            risk_assessments_available=risk_assessments_available,
            unknown_device_count=unknown_device_count,
            open_port_count=open_port_count,
            dns_grade=dns_grade,
            dns_value_label=dns_value_label,
            logger_running=bool(self._logger_worker and self._logger_worker.isRunning()),
            store_available=store_available,
            days_since_speed_test=days_since_speed_test,
            open_cve_count=open_cve_count,
            overall_grade=getattr(bm, "overall_grade", None) if bm is not None else None,
            logger_started_once=bool(qs.value("logger_started_once", False, type=bool)),
            cert_expiring_host=cert_expiring_host,
            cert_expiring_days=cert_expiring_days,
            trend_alert_host=trend_alert_host,
            trend_alert_message=trend_alert_message,
            grade_prev=grade_prev,
            grade_current=grade_current,
            new_devices_since_last_visit=getattr(self, "_new_devices_since_last_visit", 0),
            speed_drop_headline=speed_drop.get("headline", ""),
        )

        self._home_page.set_suggestions(compute_suggestions(ctx))

    def _compute_last_visit_summary(self) -> None:
        """Show 'Since you were last here' on the home page using MetricStore + QSettings."""
        from ui.widgets.review_card import note_app_used
        note_app_used()
        if not hasattr(self, "_home_page") or self._store is None:
            return
        try:
            import time as _time
            from PyQt6.QtCore import QSettings as _QS
            _s = _QS("NetSentinel", "NetSentinel")
            last_ts = int(_s.value("app/last_visit_ts", 0, type=int))
            now = int(_time.time())

            # Update the visit timestamp so next launch measures from now
            _s.setValue("app/last_visit_ts", str(now))

            if last_ts == 0:
                return  # First ever launch — nothing to compare

            hours_since = (now - last_ts) / 3600.0
            if hours_since < 0.5:
                return  # Relaunched within 30 min — not worth showing

            # Format "last visit" string
            if hours_since < 2:
                last_str = "about an hour ago"
            elif hours_since < 24:
                last_str = f"{int(hours_since)} hours ago"
            elif hours_since < 48:
                last_str = "yesterday"
            else:
                last_str = f"{int(hours_since / 24)} days ago"

            joined_events = self._store.query_device_events(
                hours=hours_since, event_types=["JOINED"]
            )
            joined_count = len({e.ip for e in joined_events})
            # Cached for _compute_suggestions' new_devices_since_last_visit
            # rule (Phase B4) — reused, not requeried; this method runs once
            # at startup (ui/app_settings.py) while _compute_suggestions runs
            # per scan, so a scan before the startup timer fires just sees 0.
            self._new_devices_since_last_visit = joined_count

            outage_events = self._store.query_device_events(
                hours=hours_since, event_types=["DOWN"]
            )
            outage_count = len(outage_events)

            # Enrich with logger RTT data if available
            logger_summary = self._build_logger_summary(hours_since)

            # S9-6: extended absence (7+ days) gets the prominent "welcome back"
            # treatment plus an alert count, instead of the routine quiet note.
            prominent = hours_since >= 168
            alert_count = 0
            if prominent:
                try:
                    alert_count = len(self._store.get_recent_alerts(hours=hours_since, limit=500))
                except Exception:
                    alert_count = 0

            self._home_page.set_last_visit_summary(
                joined_count, outage_count, last_str, logger_summary,
                alert_count=alert_count, prominent=prominent,
            )
        except Exception:
            pass  # non-fatal — home page may not be ready

    def _build_logger_summary(self, hours_since: float) -> str:
        """Return a one-line logger insight string for the 'since you were away' banner."""
        try:
            hosts = self._store.query_all_rtt_hosts(hours=hours_since)
            # The router, else an internet target. Any other device may just have been
            # asleep, which says nothing about the network.
            gateway = (getattr(self, "_net_info", None) or {}).get("gateway")
            if gateway in hosts:
                host, name = gateway, "Your router"
            else:
                host = next(filter(is_internet_host, hosts), None)
                name = f"The internet ({host})"
            if host is None:
                return ""
            points = self._store.query_rtt_history(host=host, hours=hours_since)
            if not points:
                return ""

            total = len(points)
            fails = sum(1 for p in points if p.rtt_ms < 0)     # -1 = no answer

            # Check for ≥3 consecutive complete failures
            consecutive = 0
            max_consecutive = 0
            for p in points:
                if p.rtt_ms < 0:
                    consecutive += 1
                    max_consecutive = max(max_consecutive, consecutive)
                else:
                    consecutive = 0
            if max_consecutive >= 3:
                return f"{name} did not answer {fails} of {total} checks while away"

            # Check for RTT regression vs baseline (first quarter vs last quarter)
            valid_rtts = [p.rtt_ms for p in points if p.rtt_ms is not None and p.rtt_ms > 0]
            if len(valid_rtts) >= 8:
                mid = len(valid_rtts) // 4
                baseline_avg = sum(valid_rtts[:mid]) / mid
                recent_avg = sum(valid_rtts[-mid:]) / mid
                # Nobody notices a few ms. Linux tells tenths: 0.3 became 0.6, and that was a red line on Home.
                if recent_avg > max(baseline_avg * 1.5, baseline_avg + 5):
                    return (
                        f"RTT higher than usual "
                        f"({recent_avg:.0f} ms vs {baseline_avg:.0f} ms baseline)"
                    )

            # All clear
            return f"{total} pings logged, no issues"
        except Exception:
            return ""

    def _on_log_analyse_clicked(self) -> None:
        if self._log_file_shown and self._logger_running():
            self._show_live_log()
        else:
            self._load_log_file()

    def _load_log_file(self):
        """Let the user pick any existing log CSV and show its analysis."""
        from PyQt6.QtWidgets import QFileDialog
        from pathlib import Path

        log_dir = str(user_folder("Documents") / "NetSentinel" / "logs")
        path_str, _ = QFileDialog.getOpenFileName(
            self, "Open NetSentinel Log", log_dir, "CSV Log Files (*.csv);;All Files (*)",
            options=QFileDialog.Option.DontUseNativeDialog,
        )
        if path_str:
            self._show_log_file(Path(path_str))

    def _show_log_file(self, path) -> None:
        from modules.network_logger import load_log_file
        summary = load_log_file(path)
        if not summary.entries:   # an unreadable file showed "100.0% uptime, 0 outages"
            self._log_status_lbl.setText(
                f"No log entries could be read from {path.name}. "
                "Choose a CSV file written by the Network Logger."
            )
            return
        self._log_file_shown = True
        if self._logger_running():
            self._btn_log_analyse.setText(_LIVE_LOG)
        self._log_live_table.setRowCount(0)
        for entry in summary.entries[-500:]:
            self._add_log_row(entry)
        outage_count = self._show_log_numbers(summary)
        uptime = uptime_excluding_blocked(summary).uptime_pct

        self._log_status_lbl.setText(
            f"Loaded {summary.total_pings} pings from {path.name}: "
            f"{outage_count} outage{'s' if outage_count != 1 else ''}, "
            f"{format_uptime(uptime)} uptime"
        )

        # ── Automated analysis ────────────────────────────────────────────────
        try:
            from modules.network_logger import analyse_log
            findings = analyse_log(summary)
            _sev_color = {"HIGH": _s.RED, "WARN": _s.AMBER, "INFO": _s.GREEN}
            html_parts = []
            for f in findings:
                fc = _sev_color.get(f.severity, _s.TEXT_SECONDARY)
                html_parts.append(
                    f"<p style='margin:4px 0'>"
                    f"<span style='color:{fc};font-weight:bold'>[{f.severity}] {f.category}: {f.title}</span>"
                    f"<br><span style='color:{_s.TEXT_SECONDARY}'>{f.detail}</span></p>"
                )
            self._log_analysis_box.setHtml("".join(html_parts))
        except Exception as _exc:
            # A text pane has no per-message tooltip: the raw text goes to the app log.
            self._log_analysis_box.setPlainText(worker_error_text(WE.LOG_ANALYSIS, _exc))
            record_worker_error(WE.LOG_ANALYSIS, _exc)
