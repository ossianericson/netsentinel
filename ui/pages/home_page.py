"""
HomePage — introductory landing page shown in Home mode.

Until the first scan only the scan card (hero) shows. After it: the health card, the scan
card, one next step, and the cards that have something to say.

Architecture rules observed:
  • All colours from ui.styles — no hardcoded hex values.
  • No blocking I/O. Pure display widget; all data arrives via public slots.
  • Outer scroll area so the content is never clipped on small windows.
"""
from __future__ import annotations

import logging

from PyQt6.QtCore import Qt, QSettings, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ui import styles as _s
from ui.npcap_banner import on_linux

from ui.widgets.home_widgets import (
    _GradeRing, _MiniCard,
)
from ui.widgets.home_session_widgets import (
    FreshnessStrip, GettingStartedCard,
    StandardWelcomePage, ProWelcomePage,  # noqa: F401 — re-exported for test imports
)
from ui.widgets.health_status_card import HealthStatusCard
from ui.widgets.bandwidth_hog_card import BandwidthHogCard
from ui.widgets.usage_insights_card import UsageInsightsCard
from ui.widgets.weekly_report_card import WeeklyReportCard
from ui.widgets.scan_radar_widget import ScanRadarWidget
from ui.widgets.device_detail_pane import _wire_close_icon
from ui.widgets.environment_banner import EnvironmentBanner
from ui.widgets.unclean_exit_strip import UncleanExitStrip

_log = logging.getLogger(__name__)

__all__ = ["HomePage", "StandardWelcomePage", "ProWelcomePage"]
from ui.pages.home_suggestions import _HomeSuggestionsMixin
from ui.pages.home_data_mixin import _HomeDataMixin


class HomePage(_HomeDataMixin, _HomeSuggestionsMixin, QWidget):
    """Simple landing page for new / Home-mode users."""

    #: Emitted when a mini-card is clicked; carries the target page label string.
    navigate_to = pyqtSignal(str)
    #: An app-health "Settings" CTA asks for one App Settings card (Probe Targets audit B2).
    open_settings_card = pyqtSignal(str)
    #: Emitted when the user clicks "Start Monitoring" on the stability card.
    start_monitoring_requested = pyqtSignal()
    #: Emitted from GettingStartedCard step 4 — start ARP Watch immediately.
    start_arp_requested = pyqtSignal()
    #: Emitted from GettingStartedCard step 5 — start Network Logger immediately.
    start_logger_requested = pyqtSignal()
    #: Emitted when the user clicks the refresh icon on the freshness strip.
    rescan_requested = pyqtSignal()
    #: Emitted when the user clicks "Investigate →" on a live challenge suggestion.
    investigate_live_requested = pyqtSignal()
    #: Emitted when the user clicks an alert row; carries the raw alert object.
    alert_view_requested = pyqtSignal(object)

    alerts_acknowledged = pyqtSignal()
    #: Emitted when user clicks "Add" on a hardware checklist step; carries plugin path.
    add_plugin_requested = pyqtSignal(str)
    #: Emitted when the user clicks "Email me this report →" on the weekly report card (S8-3).
    email_weekly_report_requested = pyqtSignal()

    # ── Public slot for ambient health (S2-2) ─────────────────────────────────

    def on_health_update(self, snapshot) -> None:
        """Delegate HealthWorker results to the ambient health card."""
        if hasattr(self, "_health_card"):
            self._health_card.on_health_update(snapshot)

    def show_verdict(self, headline: str, verdict) -> None:
        """Show the app-wide verdict (Dashboard._update_overall_verdict)."""
        if hasattr(self, "_health_card"):
            self._health_card.show_verdict(headline, verdict)

    def shows_verdict(self) -> bool:
        """False on a first start, when the scan card is all there is."""
        return not self._health_card.isHidden()

    # ── Public slot for bandwidth hog card (S5-4) ─────────────────────────────

    def on_bandwidth_update(self, payload: dict) -> None:
        """Delegate AppTrafficPage.top_host_changed results to the bandwidth card."""
        if hasattr(self, "_bandwidth_card"):
            self._bandwidth_card.on_bandwidth_update(payload)

    # ── Constructor ───────────────────────────────────────────────────────────

    def __init__(self, store=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._store = store
        from ui.device_labels import DeviceLabelResolver
        self._resolver = DeviceLabelResolver(store=store)
        self._alert_count = 0
        self._device_count: int = 0
        self._signals_connected: bool = False
        self._first_run_mode: bool = False
        self._current_grade: str = ""
        self._last_scan_ts: "datetime.datetime | None" = None
        self._grade_dimensions: list = []
        self._dashboard_url = "http://localhost:8765/dashboard"
        self._setup_ui()
        if self._store is not None and not self._any_device_ever_seen():
            self._set_first_run_mode(True)
        if self._store is not None:
            from PyQt6.QtCore import QTimer
            # Use a parented QTimer so it is automatically destroyed with this
            # widget.  QTimer.singleShot(0, slot) creates an un-parented timer
            # that can fire after the widget's C++ object has been deleted,
            # corrupting the heap on Linux (SIGABRT ~30 tests later).
            _t = QTimer(self)
            _t.setSingleShot(True)
            _t.timeout.connect(self._preload_from_store)
            _t.start(0)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._refresh_alert_scope_card()
        self._refresh_scan_center()
        if hasattr(self, "_usage_card"):
            self._usage_card.refresh()

    # ── Live theme switching ──────────────────────────────────────────────────

    def refresh_theme(self) -> None:
        """Re-apply theme-dependent styling after a live theme switch.

        themed_ss-registered widgets restyle automatically when apply_theme()
        re-renders the registry; this handler covers the state-dependent styles
        that are driven by cached scan data (and therefore not held in the
        registry) so the home page shows no stale colours after an
        Arctic <-> Midnight switch.
        """
        # Idempotent refreshers — re-read persisted / store state, no side effects.
        if hasattr(self, "_scan_center_dot_labels"):
            self._refresh_scan_center()
        # Re-apply cached state (strong theme-dependent bg / border colours).
        pills = getattr(self, "_last_pill_states", None)
        if pills is not None:
            self.set_monitor_pills(*pills)
        mon = getattr(self, "_last_mon_status", None)
        if mon is not None:
            self.set_monitoring_status(*mon)
        if hasattr(self, "_last_visit_card"):
            self._apply_last_visit_style(getattr(self, "_last_visit_prominent", False))
        # Grade ring paints from a colour role read live — repaint to pick it up.
        if hasattr(self, "_grade_circle"):
            self._grade_circle.update()

    # ── Alert model v3: one-time "alerts changed" card ────────────────────────
    _ALERT_SCOPE_BANNER = "alert_model_v3_home_card"

    def _build_alert_scope_card(self) -> "QWidget":
        """Explains once that device alerts became opt-in (RULE-ALERT3) and
        where the switch is. Hidden for good once dismissed, and while any
        device is marked — by then the user has found it."""
        from ui.nav.labels import NavLabel

        bar = QFrame()
        bar.setObjectName("alertScopeCard")
        _s.themed_ss(bar, lambda: _s.qss_frame("alertScopeCard", _s.BG_HOVER, _s.BORDER, radius=4))
        bar.setVisible(False)  # RULE-WIN7 — shown only after it is in a layout
        _lay = QHBoxLayout(bar)
        _lay.setContentsMargins(10, 4, 8, 4)
        _lay.setSpacing(8)
        _icon_lbl = QLabel("●")
        _icon_lbl.setFixedWidth(16)
        _s.themed_ss(_icon_lbl, lambda: _s.qss_label(_s.ACCENT, 11))
        _txt = QLabel(
            "Alerts changed: NetSentinel now tells you when your router, a mesh node, "
            "or a device you chose goes offline — not every TV or tablet. Right-click a "
            "device and pick “Alert me if this device goes down”. Alert "
            "switches are back to the new defaults."
        )
        _txt.setWordWrap(True)
        _s.themed_ss(_txt, lambda: _s.qss_label(_s.TEXT_PRIMARY, 10))
        _lay.addWidget(_icon_lbl)
        _lay.addWidget(_txt, 1)
        _go = QPushButton("Choose devices →")
        _go.setFixedHeight(20)
        _go.setCursor(Qt.CursorShape.PointingHandCursor)
        _s.themed_ss(_go, "QPushButton {{ background:transparent; color:{ACCENT}; font-size:9px;"
            " border:1px solid {ACCENT}; border-radius:3px; padding:0 6px; }}"
            "QPushButton:hover {{ background:{BG_HOVER}; color:{ACCENT}; }}"
            "QPushButton:pressed {{ background:{BORDER}; color:{TEXT_PRIMARY}; }}")
        _go.clicked.connect(lambda: self.navigate_to.emit(NavLabel.DEVICES))
        _lay.addWidget(_go)
        _dismiss = QPushButton()
        _dismiss.setFixedSize(18, 18)
        _dismiss.setFlat(True)
        _dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        _wire_close_icon(_dismiss)
        _s.themed_ss(_dismiss, lambda: _s.qss_dismiss_button(9))
        _dismiss.clicked.connect(self._dismiss_alert_scope_card)
        _lay.addWidget(_dismiss)
        return bar

    def _alert_scope_card_wanted(self) -> bool:
        from ui.context_banners import should_show_banner

        qs = QSettings("NetSentinel", "NetSentinel")
        if not qs.value("experimental/alert_model_v3", True, type=bool):
            return False
        if not should_show_banner(self._ALERT_SCOPE_BANNER):
            return False
        if self._store is None:
            return True
        try:
            known = self._store.get_known_devices()
        except Exception:
            # An unreadable store must not hide the notice.
            _log.debug("alert scope card: known devices unreadable", exc_info=True)
            return True
        return not any(kd.alert_opt_in for kd in known.values())

    def _refresh_alert_scope_card(self) -> None:
        card = getattr(self, "_alert_scope_card", None)
        if card is not None:
            card.setVisible(not self._first_run_mode and self._alert_scope_card_wanted())

    def _dismiss_alert_scope_card(self) -> None:
        from ui.context_banners import mark_banner_seen
        mark_banner_seen(self._ALERT_SCOPE_BANNER)
        self._alert_scope_card.setVisible(False)

    def _load_unclean_sessions(self) -> None:
        """Ask A1 whether the previous run ever reported a clean shutdown.

        Best-effort by design. This runs during Home's construction, on the
        startup path, and a session store that cannot be read is not a reason to
        fail a launch — it is one strip the user does not see.
        """
        try:
            from modules.session_record import find_unclean_sessions
            self._unclean_exit_strip.set_sessions(find_unclean_sessions())
        except Exception:
            pass  # non-fatal — the strip stays hidden rather than blocking startup

    def _setup_ui(self) -> None:
        self.setObjectName("homePageRoot")
        _s.themed_ss(self, "QWidget#homePageRoot {{ background:{BG_DARK}; }}")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ── Network environment banner (VPN / corporate / large subnet) ───────
        self._env_banner = EnvironmentBanner()
        outer.addWidget(self._env_banner)
        # ─────────────────────────────────────────────────────────────────────

        # ── "Closed unexpectedly last time" strip (B1) ────────────────────────
        # Populated here rather than by a caller: the records are on disk before
        # the window exists, and every other consumer of them would have to
        # repeat the read. Added before it is populated so the widget is already
        # parented when set_sessions() toggles visibility (RULE-WIN7).
        self._unclean_exit_strip = UncleanExitStrip()
        outer.addWidget(self._unclean_exit_strip)
        self._load_unclean_sessions()
        # ─────────────────────────────────────────────────────────────────────

        # ── Freshness strip — always visible above scroll area ────────────────
        self._freshness_strip = FreshnessStrip()
        self._freshness_strip.rescan_requested.connect(self.rescan_requested)
        self._freshness_strip.navigate_to.connect(self.navigate_to)
        outer.addWidget(self._freshness_strip)

        # ── App-health strip (error-surfacing S4.1) ──────────────────────────
        # "NetSentinel can't see X": a monitor, listener or alert channel that stopped
        # working. Added before any set_conditions() call can make it visible
        # (RULE-WIN7). Unconditional since S10.2 — it ships on.
        from ui.widgets.app_health_strip import AppHealthStrip
        self._app_health_strip = AppHealthStrip()
        self._app_health_strip.navigate_to.connect(self.navigate_to)
        self._app_health_strip.open_settings_card.connect(self.open_settings_card)
        outer.addWidget(self._app_health_strip)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { border:none; background:transparent; }")

        inner = QWidget()
        inner.setObjectName("homepageInner")
        _s.themed_ss(inner, "QWidget#homepageInner {{ background:{BG_DARK}; }}")
        scroll.setWidget(inner)
        outer.addWidget(scroll)

        lay = QVBoxLayout(inner)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        # ── S2-2: Ambient health status card (always visible, updates every 60s) ──
        self._health_card = HealthStatusCard()
        self._health_card.navigate_to.connect(self.navigate_to)
        lay.addWidget(self._health_card)

        # ── S5-4: "Who's hogging bandwidth?" card ──────────────────────────────
        self._bandwidth_card = BandwidthHogCard()
        self._bandwidth_card.navigate_to.connect(self.navigate_to)
        lay.addWidget(self._bandwidth_card)

        # ── S6-3: "Usage insights" card — household traffic narrative ─────────
        self._usage_card = UsageInsightsCard(store=self._store)
        self._usage_card.navigate_to.connect(self.navigate_to)
        lay.addWidget(self._usage_card)

        # ── S8-3: "Your Network Last Week" card — shown once per calendar week ─
        self._weekly_report_card = WeeklyReportCard(store=self._store)
        self._weekly_report_card.navigate_to.connect(self.navigate_to)
        self._weekly_report_card.email_requested.connect(self.email_weekly_report_requested)
        lay.addWidget(self._weekly_report_card)

        # ── Browser dashboard strip (visible when API enabled + not dismissed) ─
        self._dashboard_strip = QFrame()
        self._dashboard_strip.setObjectName("dashboardStrip")
        _s.themed_ss(self._dashboard_strip, lambda: _s.qss_frame("dashboardStrip", _s.UPDATE_BAR_BG, _s.UPDATE_BAR_BORDER, radius=4))
        self._dashboard_strip.setVisible(False)
        _ds_lay = QHBoxLayout(self._dashboard_strip)
        _ds_lay.setContentsMargins(12, 5, 8, 5)
        _ds_lay.setSpacing(8)
        _ds_icon = QLabel("⬡")
        _ds_icon.setFixedWidth(18)
        _s.themed_ss(_ds_icon, lambda: _s.qss_label(_s.UPDATE_BAR_FG, 12))
        self._ds_text = QLabel("")
        _s.themed_ss(self._ds_text, lambda: _s.qss_label(_s.UPDATE_BAR_FG, 11))
        _ds_open = QPushButton("Open ↗")
        _ds_open.setFixedHeight(24)
        _ds_open.setCursor(Qt.CursorShape.PointingHandCursor)
        _s.themed_ss(_ds_open, "QPushButton {{ background:{ACCENT}; color:{WHITE}; border:none;"
            " border-radius:3px; font-size:11px; padding:0 8px; }}"
            "QPushButton:hover {{ background:{ACCENT_DARK}; }}"
            "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
        _ds_open.clicked.connect(self._open_dashboard)
        _ds_dismiss = QPushButton()
        _ds_dismiss.setFixedSize(20, 20)
        _ds_dismiss.setToolTip(_s.safe_tooltip("Dismiss"))
        _ds_dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        _wire_close_icon(_ds_dismiss, "UPDATE_BAR_FG")
        _s.themed_ss(_ds_dismiss, lambda: _s.qss_dismiss_button(14, fg=_s.UPDATE_BAR_FG, padding="0", press_bg=_s.BG_HOVER))
        _ds_dismiss.clicked.connect(self._dismiss_dashboard_strip)
        _ds_lay.addWidget(_ds_icon)
        _ds_lay.addWidget(self._ds_text, 1)
        _ds_lay.addWidget(_ds_open)
        _ds_lay.addWidget(_ds_dismiss)
        lay.addWidget(self._dashboard_strip)

        # ── GETTING STARTED checklist (replaces separate hw strip) ──────────────
        _already_done = QSettings("NetSentinel", "NetSentinel").value(
            "setup/all_done", False, type=bool
        )
        self._setup_card_top = GettingStartedCard()
        self._setup_card_top.add_plugin_requested.connect(self.add_plugin_requested)
        self._setup_card_top.navigate_to.connect(self.navigate_to)
        self._setup_card_top.completion_done.connect(self._on_setup_complete)
        self._setup_card_top.start_arp_requested.connect(self.start_arp_requested)
        self._setup_card_top.start_logger_requested.connect(self.start_logger_requested)
        # Skip the checklist immediately on subsequent launches once setup is done
        if _already_done:
            self._setup_card_top.setVisible(False)
        lay.addWidget(self._setup_card_top)

        # ── Setup completion celebration card (shown when all steps done) ──────
        self._setup_complete_card = QFrame()
        self._setup_complete_card.setObjectName("setupCompleteCard")
        _s.themed_ss(self._setup_complete_card, lambda: _s.qss_frame("setupCompleteCard", _s.GREEN_BG, _s.alpha(_s.GREEN, 0x44),
                      radius=_s.CARD_RADIUS, border_left=_s.GREEN))
        _sc_lay = QVBoxLayout(self._setup_complete_card)
        _sc_lay.setContentsMargins(14, 12, 14, 12)
        _sc_lay.setSpacing(6)
        _sc_title = QLabel("✓  Setup complete — you're ready to go")
        _s.themed_ss(_sc_title, "font-size:12px; font-weight:bold; color:{GREEN};"
            " background:transparent; border:none;")
        _sc_sub = QLabel(
            "NetSentinel has 60+ tools — the Feature Guide is the quickest way "
            "to find what to explore next."
        )
        _sc_sub.setWordWrap(True)
        _s.themed_ss(_sc_sub, lambda: _s.qss_muted_label(11))
        _sc_btn_row = QHBoxLayout()
        _sc_btn_row.setSpacing(16)
        _sc_explore = QPushButton("Explore features →")
        _sc_explore.setFlat(True)
        _sc_explore.setCursor(Qt.CursorShape.PointingHandCursor)
        _s.themed_ss(_sc_explore, "QPushButton {{ color:{ACCENT}; font-size:11px; background:transparent;"
            " border:none; padding:0; }}"
            "QPushButton:hover {{ color:{ACCENT_DARK}; background:transparent; }}"
            "QPushButton:pressed {{ color:{ACCENT_DARK}; background:transparent; }}")
        _sc_explore.clicked.connect(lambda: self.navigate_to.emit("Feature Guide"))
        _sc_summary = QPushButton("View this week’s summary →")
        _sc_summary.setFlat(True)
        _sc_summary.setCursor(Qt.CursorShape.PointingHandCursor)
        _s.themed_ss(_sc_summary, "QPushButton {{ color:{ACCENT}; font-size:11px; background:transparent;"
            " border:none; padding:0; }}"
            "QPushButton:hover {{ color:{ACCENT_DARK}; background:transparent; }}"
            "QPushButton:pressed {{ color:{ACCENT_DARK}; background:transparent; }}")
        _sc_summary.clicked.connect(lambda: self.navigate_to.emit("Dashboard"))
        _sc_advanced = QPushButton("Advanced settings →")
        _sc_advanced.setFlat(True)
        _sc_advanced.setCursor(Qt.CursorShape.PointingHandCursor)
        _sc_advanced.setToolTip(_s.safe_tooltip(
            "SMTP, SNMP, API keys and other technical configuration live here — "
            "optional, and never required to use NetSentinel."
        ))
        _s.themed_ss(_sc_advanced, "QPushButton {{ color:{ACCENT}; font-size:11px; background:transparent;"
            " border:none; padding:0; }}"
            "QPushButton:hover {{ color:{ACCENT_DARK}; background:transparent; }}"
            "QPushButton:pressed {{ color:{ACCENT_DARK}; background:transparent; }}")
        _sc_advanced.clicked.connect(lambda: self.navigate_to.emit("Settings"))
        _sc_btn_row.addWidget(_sc_explore)
        _sc_btn_row.addWidget(_sc_summary)
        _sc_btn_row.addWidget(_sc_advanced)
        _sc_btn_row.addStretch()
        _sc_lay.addWidget(_sc_title)
        _sc_lay.addWidget(_sc_sub)
        _sc_lay.addLayout(_sc_btn_row)
        lay.addWidget(self._setup_complete_card)
        self._setup_complete_card.setVisible(_already_done)

        # ── Since you were last here (hidden until data loaded) ───────────────
        # S9-6: reused for both the routine "since last visit" note and the
        # more prominent 7+ day "welcome back" recovery card — style/icon/title
        # are swapped at runtime by _apply_last_visit_style() rather than
        # building a second widget.
        self._last_visit_card = QFrame()
        self._last_visit_card.setObjectName("lastVisitCard")
        self._last_visit_card.setVisible(False)
        lv_lay = QHBoxLayout(self._last_visit_card)
        lv_lay.setContentsMargins(12, 8, 12, 8)
        lv_lay.setSpacing(10)
        self._lv_icon = QLabel("◷")
        self._lv_icon.setFixedWidth(20)
        lv_text_col = QVBoxLayout()
        lv_text_col.setSpacing(1)
        self._lv_title = QLabel("")
        self._lv_title.setVisible(False)
        self._lv_text = QLabel("")
        self._lv_text.setWordWrap(True)
        lv_text_col.addWidget(self._lv_title)
        lv_text_col.addWidget(self._lv_text)
        lv_lay.addWidget(self._lv_icon)
        lv_lay.addLayout(lv_text_col, 1)
        self._apply_last_visit_style(prominent=False)
        lay.addWidget(self._last_visit_card)

        # ── DASH-1: "Action needed" card ─────────────────────────────────────
        self._action_card = QFrame()
        self._action_card.setObjectName("actionCard")
        _s.themed_ss(
            self._action_card,
            lambda: f"QFrame#actionCard {{ background:{_s.BG_CARD}; border:1px solid {_s.alpha(_s.RED, 0x44)};"
            f" border-left:3px solid {_s.RED}; border-radius:{_s.CARD_RADIUS}; }}",
        )
        self._action_card.setVisible(False)
        _ac_outer = QVBoxLayout(self._action_card)
        _ac_outer.setContentsMargins(14, 10, 14, 10)
        _ac_outer.setSpacing(6)
        _ac_hdr_row = QHBoxLayout()
        _ac_hdr_lbl = QLabel("⚠  Action needed")
        _s.themed_ss(_ac_hdr_lbl, "font-size:12px; font-weight:bold; color:{RED};"
            " background:transparent; border:none;")
        _ac_hdr_row.addWidget(_ac_hdr_lbl)
        _ac_hdr_row.addStretch()
        # The card only ever lists the 5 newest alerts. Without this count the
        # backlog is invisible: acking the visible 5 just promotes the next 5
        # on the following refresh, which reads as "they came straight back".
        self._ac_count_lbl = QLabel("")
        _s.themed_ss(self._ac_count_lbl, "font-size:10px; color:{TEXT_MUTED};"
            " background:transparent; border:none;")
        self._ac_count_lbl.setVisible(False)
        _ac_hdr_row.addWidget(self._ac_count_lbl)
        self._ac_ack_all_btn = QPushButton("✓ Acknowledge all")
        self._ac_ack_all_btn.setFixedHeight(20)
        self._ac_ack_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        _s.themed_ss(self._ac_ack_all_btn, "QPushButton {{ background:transparent; color:{TEXT_MUTED};"
            " border:1px solid {BORDER}; border-radius:3px; font-size:10px; padding:0 8px; }}"
            "QPushButton:hover {{ color:{GREEN}; border-color:{GREEN}; }}"
            "QPushButton:pressed {{ background:{BG_HOVER}; color:{TEXT_MUTED}; }}")
        _ac_hdr_row.addWidget(self._ac_ack_all_btn)
        self._ac_ack_all_btn.setVisible(False)
        self._ac_ack_all_btn.clicked.connect(self._ack_all_alerts)
        _ac_outer.addLayout(_ac_hdr_row)

        # ── ALERT-3: per-alert rows with inline ack ───────────────────────────
        self._ac_alert_rows_widget = QWidget()
        self._ac_alert_rows_widget.setStyleSheet("background:transparent;")
        self._ac_alert_rows_lay = QVBoxLayout(self._ac_alert_rows_widget)
        self._ac_alert_rows_lay.setContentsMargins(0, 0, 0, 0)
        self._ac_alert_rows_lay.setSpacing(2)
        self._ac_alert_rows_widget.setVisible(False)
        _ac_outer.addWidget(self._ac_alert_rows_widget)

        self._ac_view_all_btn = QPushButton("View all alerts →")
        self._ac_view_all_btn.setFixedHeight(22)
        self._ac_view_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        _s.themed_ss(self._ac_view_all_btn, "QPushButton {{ background:transparent; color:{AMBER}; border:none;"
            " font-size:10px; padding:0; text-align:left; }}"
            "QPushButton:hover {{ color:{RED}; }}"
            "QPushButton:pressed {{ background:{BG_HOVER}; color:{INLINE_WARN_FG}; }}")
        self._ac_view_all_btn.clicked.connect(lambda: self.navigate_to.emit("Notifications"))
        self._ac_view_all_btn.setVisible(False)
        _ac_outer.addWidget(self._ac_view_all_btn)

        lay.addWidget(self._action_card)

        # ── Post-scan delta banner (hidden until 2nd+ scan) ───────────────────
        self._delta_banner = QFrame()
        self._delta_banner.setObjectName("deltaBanner")
        _s.themed_ss(self._delta_banner, lambda: _s.qss_frame("deltaBanner", radius=_s.CARD_RADIUS))
        self._delta_banner.setVisible(False)
        _db_lay = QHBoxLayout(self._delta_banner)
        _db_lay.setContentsMargins(12, 6, 8, 6)
        _db_lay.setSpacing(10)
        self._delta_chips_lbl = QLabel("")
        _s.themed_ss(self._delta_chips_lbl, lambda: _s.qss_label(_s.TEXT_PRIMARY, 11))
        _db_dismiss = QPushButton()
        _db_dismiss.setFixedSize(20, 20)
        _db_dismiss.setToolTip(_s.safe_tooltip("Dismiss"))
        _db_dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        _wire_close_icon(_db_dismiss)
        _s.themed_ss(_db_dismiss, lambda: _s.qss_dismiss_button(14, fg=_s.TEXT_MUTED, padding="0", press_bg=_s.BG_HOVER))
        _db_dismiss.clicked.connect(
            lambda: (self._delta_banner.setVisible(False), self.window().activateWindow())
        )
        _db_lay.addWidget(self._delta_chips_lbl, 1)
        _db_lay.addWidget(_db_dismiss)
        lay.addWidget(self._delta_banner)

        # ── Milestone banner (hidden until a milestone is reached) ────────────
        self._milestone_banner = QFrame()
        self._milestone_banner.setObjectName("milestoneBanner")
        _s.themed_ss(self._milestone_banner, "QFrame#milestoneBanner {{ background:{BG_CARD};"
            " border:1px solid {BORDER}; border-left:3px solid {ACCENT};"
            " border-radius:{CARD_RADIUS}; }}")
        self._milestone_banner.setVisible(False)
        _mb_lay = QHBoxLayout(self._milestone_banner)
        _mb_lay.setContentsMargins(12, 8, 8, 8)
        _mb_lay.setSpacing(10)
        self._milestone_lbl = QLabel("")
        self._milestone_lbl.setWordWrap(True)
        _s.themed_ss(self._milestone_lbl, lambda: _s.qss_label(_s.TEXT_PRIMARY, 11))
        _mb_dismiss = QPushButton()
        _mb_dismiss.setFixedSize(20, 20)
        _mb_dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        _wire_close_icon(_mb_dismiss)
        _s.themed_ss(_mb_dismiss, lambda: _s.qss_dismiss_button(14, fg=_s.TEXT_MUTED, padding="0", press_bg=_s.BG_HOVER))
        _mb_dismiss.clicked.connect(
            lambda: (self._milestone_banner.setVisible(False), self.window().activateWindow())
        )
        _mb_lay.addWidget(self._milestone_lbl, 1)
        _mb_lay.addWidget(_mb_dismiss)
        lay.addWidget(self._milestone_banner)

        # ── Scan Center card (always visible — 5 scan categories with state dots) ─
        self._scan_center_card = self._build_scan_center_card()
        lay.addWidget(self._scan_center_card)

        # ── Live challenge banner (hidden until Network Logger detects an anomaly) ───
        self._live_challenge_banner = QFrame()
        self._live_challenge_banner.setObjectName("liveChallengeBar")
        _s.themed_ss(self._live_challenge_banner, lambda: _s.qss_frame("liveChallengeBar", _s.AMBER_BG, _s.AMBER, radius=_s.CARD_RADIUS, border_left=_s.AMBER))
        self._live_challenge_banner.setVisible(False)
        _lc_lay = QHBoxLayout(self._live_challenge_banner)
        _lc_lay.setContentsMargins(12, 8, 8, 8)
        _lc_lay.setSpacing(8)
        _lc_icon = QLabel("▲")
        _lc_icon.setFixedWidth(16)
        _s.themed_ss(_lc_icon, lambda: _s.qss_label(_s.AMBER, 11))
        self._lc_text = QLabel("")
        self._lc_text.setWordWrap(True)
        _s.themed_ss(self._lc_text, lambda: _s.qss_label(_s.TEXT_PRIMARY, 11))
        self._lc_diagnose = QPushButton("Investigate →")
        self._lc_diagnose.setFixedHeight(24)
        self._lc_diagnose.setCursor(Qt.CursorShape.PointingHandCursor)
        _s.themed_ss(
            self._lc_diagnose,
            lambda: f"QPushButton {{ background:transparent; color:{_s.AMBER}; font-size:11px;"
            f" border:1px solid {_s.alpha(_s.AMBER, 0x88)}; border-radius:3px; padding:0 8px; }}"
            f"QPushButton:hover {{ background:{_s.alpha(_s.AMBER, 0x22)}; color:{_s.AMBER}; }}"
            f"QPushButton:pressed {{ background:{_s.BG_HOVER}; color:{_s.AMBER}; }}",
        )
        _lc_dismiss = QPushButton()
        _lc_dismiss.setFixedSize(20, 20)
        _lc_dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        _wire_close_icon(_lc_dismiss)
        _s.themed_ss(_lc_dismiss, lambda: _s.qss_dismiss_button(14, fg=_s.TEXT_MUTED, padding="0", press_bg=_s.BG_HOVER))
        self._lc_diagnose.clicked.connect(lambda: self.investigate_live_requested.emit())
        _lc_dismiss.clicked.connect(lambda: self._live_challenge_banner.setVisible(False))
        _lc_lay.addWidget(_lc_icon)
        _lc_lay.addWidget(self._lc_text, 1)
        _lc_lay.addWidget(self._lc_diagnose)
        _lc_lay.addWidget(_lc_dismiss)
        lay.addWidget(self._live_challenge_banner)

        # ── Hero card ─────────────────────────────────────────────────────────
        self._hero_card = hero = QFrame()
        hero.setObjectName("heroCard")
        _s.themed_ss(hero, lambda: _s.qss_frame("heroCard", radius=_s.CARD_RADIUS))
        hero_lay = QHBoxLayout(hero)
        hero_lay.setContentsMargins(16, 16, 16, 16)
        hero_lay.setSpacing(16)

        self._grade_circle = _GradeRing()
        self._grade_circle.setToolTip(_s.safe_tooltip(
            "Network Grade \u2014 A\u2013F score across 8 health dimensions:\n"
            "Uptime, Latency, Jitter, DNS Speed, Download Speed,\n"
            "Device Safety, STP Health, Broadcast Storm Level.\n"
            "Click (?) to see the full breakdown."
        ))
        self._grade_details_btn = QPushButton("?")
        self._grade_details_btn.setFixedSize(20, 18)
        self._grade_details_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._grade_details_btn.setToolTip(_s.safe_tooltip("Show grade breakdown"))
        self._grade_details_btn.setVisible(False)
        _s.themed_ss(self._grade_details_btn, "QPushButton {{ background:transparent; color:{TEXT_SECONDARY}; border:none;"
            " font-size:10px; border-radius:3px; }}"
            "QPushButton:hover {{ color:{TEXT_PRIMARY}; background:{BORDER}; }}"
            "QPushButton:pressed {{ background:{BG_HOVER}; color:{TEXT_SECONDARY}; }}")
        self._grade_details_btn.clicked.connect(self._show_grade_breakdown)
        # HOME-2: week-over-week grade delta chip
        self._grade_delta_lbl = QLabel("")
        self._grade_delta_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._grade_delta_lbl.setVisible(False)
        _s.themed_ss(self._grade_delta_lbl, lambda: _s.qss_muted_label(10))

        _grade_col = QVBoxLayout()
        _grade_col.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        _grade_col.setSpacing(2)
        _grade_col.addWidget(self._grade_circle)
        self._grade_circle.setVisible(False)        # on_grade(): an empty ring says nothing
        _grade_col.addWidget(self._grade_delta_lbl, 0, Qt.AlignmentFlag.AlignHCenter)
        _grade_col.addWidget(self._grade_details_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        hero_lay.addLayout(_grade_col)

        right = QVBoxLayout()
        right.setSpacing(4)

        self._hero_title = QLabel("What's on your network?")
        _s.themed_ss(self._hero_title, "font-size:14px; font-weight:bold; color:{TEXT_PRIMARY};"
            " background:transparent; border:none;")
        self._hero_sub = QLabel("")     # _update_hero_sub()
        self._hero_sub.setVisible(False)
        _s.themed_ss(self._hero_sub, "font-size:11px; color:{TEXT_SECONDARY};"
            " background:transparent; border:none;")
        self._hero_sub.setWordWrap(True)

        # Primary + secondary action row
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self._btn_scan = QPushButton("\u25b6  Scan Network")
        self._btn_scan.setObjectName("btnScanHero")
        self._btn_diagnose = QPushButton("\u25c6  What\u2019s Wrong?")
        self._btn_diagnose.setToolTip(_s.safe_tooltip(
            "Pick a symptom \u2014 slow, dropping, or no connection \u2014 and get a plain-English diagnosis"
        ))
        _s.themed_ss(self._btn_diagnose, "QPushButton {{ min-height: 34px; font-size: 12px; font-weight: 600;"
            " background: {ACCENT}; color: {WHITE};"
            " border: none; border-radius: 4px; padding: 0 14px; }}"
            "QPushButton:hover {{ background: {ACCENT_DARK}; }}"
            "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
        # Inline radar + progress label — shown only while scanning
        self._radar = ScanRadarWidget()
        self._radar.setFixedSize(54, 54)
        self._radar.setVisible(False)

        self._scan_progress_lbl = QLabel("")
        _s.themed_ss(self._scan_progress_lbl, "font-size:11px; color:{TEXT_SECONDARY};"
            " background:transparent; border:none;")
        self._scan_progress_lbl.setVisible(False)

        btn_row.addWidget(self._btn_scan)
        btn_row.addWidget(self._btn_diagnose)
        btn_row.addSpacing(8)
        btn_row.addWidget(self._radar)
        btn_row.addSpacing(4)
        btn_row.addWidget(self._scan_progress_lbl)
        btn_row.addStretch()

        # Tertiary follow-up action \u2014 visually separated, link-style
        isp_row = QHBoxLayout()
        isp_row.setSpacing(0)
        self._btn_isp = QPushButton("Network Health Report")
        self._btn_isp.setToolTip(_s.safe_tooltip("Generate a Network Health Report \u2014 great for ISP support tickets"))
        _s.themed_ss(self._btn_isp, "QPushButton {{ min-height: 22px; font-size: 11px; font-weight: 500;"
            " background: transparent; color: {TEXT_MUTED};"
            " border: none; padding: 0; text-decoration: underline; }}"
            "QPushButton:hover {{ color: {ACCENT}; }}"
            "QPushButton:pressed {{ background:{BG_HOVER}; color:{TEXT_MUTED}; }}")
        isp_row.addWidget(self._btn_isp)
        isp_row.addStretch()

        right.addWidget(self._hero_title)
        right.addWidget(self._hero_sub)
        right.addSpacing(4)
        right.addLayout(btn_row)
        right.addLayout(isp_row)
        hero_lay.addLayout(right, 1)

        # Right under the health card: it holds the one thing a new user has to do.
        lay.insertWidget(1, hero)

        # ── The next step, directly under the scan card (hidden until computed) ─
        self._suggestions_sec = QLabel("WHAT TO DO NEXT")
        _s.themed_ss(self._suggestions_sec, "font-size:10px; color:{TEXT_SECONDARY}; background:transparent;"
            " border:none; padding-top:4px; letter-spacing:1px;")
        self._suggestions_sec.setVisible(False)
        lay.insertWidget(2, self._suggestions_sec)

        self._suggestions_card = QFrame()
        self._suggestions_card.setObjectName("suggestionsCard")
        _s.themed_ss(self._suggestions_card, lambda: _s.qss_frame("suggestionsCard", radius=_s.CARD_RADIUS))
        self._suggestions_card.setVisible(False)
        self._suggestions_inner = QVBoxLayout(self._suggestions_card)
        self._suggestions_inner.setContentsMargins(12, 8, 12, 8)
        self._suggestions_inner.setSpacing(4)
        lay.insertWidget(3, self._suggestions_card)

        # ── Feature search bar ────────────────────────────────────────────────
        self._search_card = search_card = QFrame()
        search_card.setObjectName("searchCard")
        _s.themed_ss(search_card, lambda: _s.qss_frame("searchCard", radius=_s.CARD_RADIUS))
        search_outer = QVBoxLayout(search_card)
        search_outer.setContentsMargins(10, 8, 10, 8)
        search_outer.setSpacing(6)

        self._home_search = QLineEdit()
        self._home_search.setPlaceholderText(
            "Search features — try 'wifi', 'arp', 'heatmap', 'dns'…"
        )
        self._home_search.setFixedHeight(30)
        _s.themed_ss(self._home_search, "QLineEdit {{ background:{BG_DARK}; border:1px solid {BORDER};"
            " border-radius:4px; color:{TEXT_PRIMARY}; font-size:11px; padding:0 8px; }}"
            "QLineEdit:focus {{ border-color:{ACCENT}; }}")
        self._home_search.textChanged.connect(self._apply_home_search)
        search_outer.addWidget(self._home_search)

        self._search_results = QFrame()
        self._search_results.setObjectName("searchResults")
        self._search_results.setStyleSheet("QFrame#searchResults { background:transparent; border:none; }")
        self._search_results.setVisible(False)
        self._search_results_inner = QVBoxLayout(self._search_results)
        self._search_results_inner.setContentsMargins(0, 2, 0, 0)
        self._search_results_inner.setSpacing(3)
        search_outer.addWidget(self._search_results)

        lay.addWidget(search_card)

        # ── "Three things" section label ──────────────────────────────────────
        self._sec1_lbl = QLabel("THE THREE THINGS THAT MATTER")
        _s.themed_ss(self._sec1_lbl, "font-size:10px; color:{TEXT_SECONDARY}; background:transparent;"
            " border:none; padding-top:4px; letter-spacing:1px;")
        lay.addWidget(self._sec1_lbl)

        # ── Mini-card row — three equal-width columns ────────────────────────
        self._mini_cards_widget = QWidget()
        self._mini_cards_widget.setStyleSheet("background:transparent;")
        card_row = QHBoxLayout(self._mini_cards_widget)
        card_row.setContentsMargins(0, 0, 0, 0)
        card_row.setSpacing(8)
        self._speed_card     = _MiniCard("\u21af", "Speed",     "\u2013", "not tested yet")
        self._stability_card = _MiniCard("\u25ce", "Stability", "\u2013", "not measured yet")
        self._devices_card   = _MiniCard("\u2295", "Devices",   "\u2013", "not scanned yet")
        for _card in (self._speed_card, self._stability_card, self._devices_card):
            card_row.addWidget(_card, 1)  # stretch=1 → equal width
        self._speed_card.clicked.connect(
            lambda: self.navigate_to.emit("Speed Test"))
        self._stability_card.clicked.connect(
            lambda: self.navigate_to.emit("DNS & Stability"))
        self._devices_card.clicked.connect(
            lambda: self.navigate_to.emit("Devices"))
        lay.addWidget(self._mini_cards_widget)

        # ── Monitoring status pills (NUX-3) ───────────────────────────────────
        self._monitoring_pills_row = QWidget()
        self._monitoring_pills_row.setStyleSheet("background:transparent;")
        _pills_lay = QHBoxLayout(self._monitoring_pills_row)
        _pills_lay.setContentsMargins(0, 4, 0, 0)
        _pills_lay.setSpacing(6)

        _pills_hdr = QLabel("MONITORING")
        _s.themed_ss(_pills_hdr, "font-size:9px; color:{TEXT_SECONDARY}; background:transparent;"
            " border:none; letter-spacing:1px;")
        _pills_lay.addWidget(_pills_hdr)
        _pills_lay.addSpacing(4)

        def _pill(label: str, target: str) -> QPushButton:
            b = QPushButton(f"○  {label}")
            b.setFixedHeight(22)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            _s.themed_ss(b, "QPushButton {{ background:{BG_CARD}; color:{TEXT_MUTED}; font-size:10px;"
                " border:1px solid {BORDER}; border-radius:11px; padding:1px 10px; }}"
                "QPushButton:hover {{ background:{BG_HOVER}; }}"
                "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
            b.clicked.connect(lambda _=False, t=target: self.navigate_to.emit(t))
            return b

        self._pill_arp    = _pill("ARP Watch",       "ARP Spoof Watch")
        self._pill_dhcp   = _pill("DHCP Watch",      "DHCP Rogue Monitor")
        self._pill_storm  = _pill("Broadcast Storm", "Broadcast Storm")
        self._pill_logger = _pill("Network Logger",  "Network Logger")
        self._pill_arp.setToolTip(_s.safe_tooltip(
            "ARP Watch monitors for MAC address impersonation (ARP spoofing).\n"
            "Attackers use this to intercept traffic on your network.\n"
            "Click to open ARP Spoof Watch and enable monitoring."
        ))
        self._pill_dhcp.setToolTip(_s.safe_tooltip(
            "DHCP Watch detects rogue DHCP servers that could redirect your traffic.\n"
            "A rogue server assigns itself as your DNS, intercepting all lookups.\n"
            "Click to open DHCP Rogue Monitor."
        ))
        self._pill_storm.setToolTip(_s.safe_tooltip(
            "Broadcast Storm monitor listens for flood-level broadcast traffic\n"
            "that can slow or freeze your entire network.\n"
            + on_linux("Needs the right to listen to the network.", "Requires Npcap and administrator rights.")
            + " Click to open."
        ))
        self._pill_logger.setToolTip(_s.safe_tooltip(
            "Network Logger records your connection stability (RTT, jitter, packet loss)\n"
            "continuously in the background. Start it once to build a history timeline.\n"
            "Click to open Network Logger and start recording."
        ))
        for _p in (self._pill_arp, self._pill_dhcp, self._pill_storm, self._pill_logger):
            _pills_lay.addWidget(_p)
        _pills_lay.addStretch()
        lay.addWidget(self._monitoring_pills_row)

        # Persistent hint label below pills (always visible with the pills row)
        self._monitoring_pills_hint = QLabel(
            "Continuous monitors — click any pill to configure"
        )
        _s.themed_ss(self._monitoring_pills_hint, lambda: _s.qss_muted_label(10))
        lay.addWidget(self._monitoring_pills_hint)

        # ── Alert model v3: one-time "alerts changed" card ─────────────────────
        self._alert_scope_card = self._build_alert_scope_card()
        lay.addWidget(self._alert_scope_card)
        self._refresh_alert_scope_card()

        _nudge_row = QHBoxLayout()
        _nudge_row.setContentsMargins(0, 2, 0, 0)
        _nudge_row.setSpacing(8)
        self._monitoring_nudge = QLabel("Monitoring is off.")
        self._monitoring_nudge.setVisible(False)
        _s.themed_ss(self._monitoring_nudge, "font-size:11px; color:{TEXT_SECONDARY}; background:transparent;"
            " border:none;")
        _nudge_row.addWidget(self._monitoring_nudge)
        self._btn_start_logger = QPushButton("▶  Start Network Logger")
        self._btn_start_logger.setFixedHeight(22)
        self._btn_start_logger.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_start_logger.setVisible(False)
        self._btn_start_logger.setToolTip(_s.safe_tooltip(
            "Start the Network Logger to record connection stability in the background.\n"
            "It logs RTT, jitter, and packet loss continuously so you can spot patterns."
        ))
        _s.themed_ss(self._btn_start_logger, "QPushButton {{ background:transparent; color:{ACCENT}; font-size:10px;"
            " border:1px solid {ACCENT}; border-radius:11px; padding:1px 10px; }}"
            "QPushButton:hover {{ background:{BG_HOVER}; }}"
            "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
        self._btn_start_logger.clicked.connect(self.start_monitoring_requested)
        _nudge_row.addWidget(self._btn_start_logger)
        _nudge_row.addStretch()
        lay.addLayout(_nudge_row)

        # ── Stability monitoring card ─────────────────────────────────────────
        self._sec_mon_lbl = QLabel("STABILITY MONITORING")
        _s.themed_ss(self._sec_mon_lbl, "font-size:10px; color:{TEXT_SECONDARY}; background:transparent;"
            " border:none; padding-top:4px; letter-spacing:1px;")
        lay.addWidget(self._sec_mon_lbl)

        self._mon_card = QFrame()
        self._mon_card.setObjectName("monCard")
        _s.themed_ss(self._mon_card, lambda: _s.qss_frame("monCard", radius=_s.CARD_RADIUS))
        mon_lay = QHBoxLayout(self._mon_card)
        mon_lay.setContentsMargins(14, 10, 14, 10)
        mon_lay.setSpacing(10)

        self._mon_dot = QLabel("●")
        self._mon_dot.setFixedWidth(12)
        _s.themed_ss(self._mon_dot, lambda: _s.qss_muted_label(9))
        self._mon_status_lbl = QLabel(
            "Not running — start to log connection stability over time."
        )
        _s.themed_ss(self._mon_status_lbl, lambda: _s.qss_muted_label(11))
        self._mon_status_lbl.setWordWrap(True)

        self._btn_mon_start = QPushButton("Start Monitoring")
        self._btn_mon_start.setFixedHeight(28)
        _s.themed_ss(self._btn_mon_start, "QPushButton {{ background:{ACCENT}; color:{WHITE}; border:none;"
            " border-radius:4px; font-size:11px; font-weight:600; padding:0 12px; }}"
            "QPushButton:hover {{ background:{ACCENT_DARK}; }}"
            "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
        self._btn_mon_start.clicked.connect(self.start_monitoring_requested)

        self._btn_mon_view = QPushButton("View Log →")
        self._btn_mon_view.setFlat(True)
        self._btn_mon_view.setCursor(Qt.CursorShape.PointingHandCursor)
        _s.themed_ss(self._btn_mon_view, "QPushButton {{ color:{ACCENT}; font-size:11px;"
            " background:transparent; border:none; padding:0; }}"
            "QPushButton:hover {{ color:{ACCENT_DARK}; }}"
            "QPushButton:pressed {{ background:{BG_HOVER}; color:{ACCENT}; }}")
        self._btn_mon_view.clicked.connect(lambda: self.navigate_to.emit("Network Logger"))

        mon_lay.addWidget(self._mon_dot)
        mon_lay.addWidget(self._mon_status_lbl, 1)
        mon_lay.addWidget(self._btn_mon_start)
        mon_lay.addWidget(self._btn_mon_view)
        lay.addWidget(self._mon_card)

        # ── Recent alerts section label ──────────────────────────────────
        self._alerts_hdr_row = QWidget()
        self._alerts_hdr_row.setStyleSheet("background:transparent;")
        _ahr_lay = QHBoxLayout(self._alerts_hdr_row)
        _ahr_lay.setContentsMargins(0, 4, 0, 0)
        _ahr_lay.setSpacing(0)
        self._sec2_lbl = QLabel("RECENT ALERTS")
        _s.themed_ss(self._sec2_lbl, "font-size:10px; color:{TEXT_SECONDARY}; background:transparent;"
            " border:none; letter-spacing:1px;")
        _ahr_lay.addWidget(self._sec2_lbl)
        _ahr_lay.addStretch()
        lay.addWidget(self._alerts_hdr_row)

        # ── Alert card ────────────────────────────────────────────────────────
        self._alert_card = QFrame()
        self._alert_card.setObjectName("alertCard")
        _s.themed_ss(self._alert_card, lambda: _s.qss_frame("alertCard", radius=_s.CARD_RADIUS))
        self._alert_inner = QVBoxLayout(self._alert_card)
        self._alert_inner.setContentsMargins(12, 8, 12, 8)
        self._alert_inner.setSpacing(2)

        self._no_alerts_lbl = QLabel("No alerts. NetSentinel tells you when your internet, your "
                                     "router or a device you picked goes down.")
        self._no_alerts_lbl.setWordWrap(True)
        _s.themed_ss(self._no_alerts_lbl, "font-size:11px; color:{TEXT_SECONDARY};"
            " background:transparent; border:none;")
        self._alert_inner.addWidget(self._no_alerts_lbl)
        # Permanent footer — always visible; text changes to "No other alerts" once rows appear
        self._no_other_alerts_lbl = QLabel()
        self._no_other_alerts_lbl.setVisible(False)
        _s.themed_ss(self._no_other_alerts_lbl, "font-size:10px; color:{TEXT_SECONDARY};"
            " background:transparent; border:none;")
        self._alert_inner.addWidget(self._no_other_alerts_lbl)
        lay.addWidget(self._alert_card)

        lay.addStretch()

