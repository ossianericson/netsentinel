"""
SettingsPage — Application settings and customisation hub.

This is the primary place for all user-facing customisation:
  - Colour theme picker (front-and-centre)
  - Display preferences
  - Keyboard-shortcut reminder

Architecture rules observed:
  • All colours from ui/styles — no hardcoded hex values.
  • No blocking I/O on the main thread.
  • QSettings used for persistence (same org/app as rest of codebase).
"""
from __future__ import annotations

from PyQt6.QtCore import Qt, QSettings, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QDoubleSpinBox,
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

from ui.pages.settings_cards import (
    _card,
    _SettingsCardsMixin,
)
from ui.pages.settings_probe_check import SYSTEM_DNS_LABEL, TEST_LABEL, _ProbeCheckMixin

class SettingsPage(_ProbeCheckMixin, _SettingsCardsMixin, QWidget):
    """
    Dedicated settings and customisation page shown in the sidebar.
    Contains the theme picker, display preferences, and shortcuts reference.
    """

    #: Emitted when the user clicks "Reload OUI database" in the Maintenance card.
    reload_oui_requested = pyqtSignal()
    #: Emitted when the user clicks "Reset all dismissed notices".
    reset_dismissed_requested = pyqtSignal()
    #: Emitted when "Export All Data" is clicked; dashboard handles the store reference.
    export_all_requested = pyqtSignal()
    #: Emitted when "Restart guided tour" is clicked; the dashboard runs the tour.
    restart_tour_requested = pyqtSignal()
    #: Emitted when "Configure →" is clicked in the integrations card.
    navigate_to = pyqtSignal(str)
    #: Simple menu on/off (trust week, session 7) — the dashboard rebuilds the rail.
    simple_menu_changed = pyqtSignal(bool)
    #: Emitted with the new ProbeSettings after a successful Probe Targets save; app.py
    #: applies it to the running background monitors (audit A1, RULE-DW2).
    probe_settings_changed = pyqtSignal(object)

    # category → set of card titles
    _CATEGORY_MAP: dict[str, set[str]] = {
        "Appearance":   {"Appearance — Colour Theme", "Display"},
        "Monitoring":   {"Network Scanning", "Scheduled Full Scan", "Internet plan: speed and data cap", "Probe Targets"},
        "Alerts":       {"Notifications & Tray"},
        "Integrations": {"Active Integrations", "Plugin Marketplace"},
        "Advanced":     {"App Health", "Maintenance", "Keyboard Shortcuts",
                         "Configuration Status"},
    }

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("contentArea")
        self._all_cards: list[tuple[QFrame, str, str, str]] = []  # (card, title, kw, category)
        self._active_category: str = "All"
        self._autostart_query_started = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Header with dirty indicator
        hdr_container = QFrame()
        _s.themed_ss(hdr_container, "QFrame {{ background:transparent; border-bottom:1px solid {BORDER}; }}")
        hdr_lay = QHBoxLayout(hdr_container)
        hdr_lay.setContentsMargins(20, 16, 20, 12)
        hdr_lay.setSpacing(8)
        hdr_title = QLabel("Settings & Customisation")
        _s.themed_ss(hdr_title, "color:{TEXT_PRIMARY}; font-size:18px; font-weight:bold;"
            " padding:0; background:transparent; border:none;")
        self._saved_lbl = QLabel("✓ Saved")
        _s.themed_ss(self._saved_lbl, "font-size:10px; color:{GREEN}; background:transparent; border:none;")
        self._saved_lbl.setVisible(False)
        hdr_lay.addWidget(hdr_title)
        hdr_lay.addSpacing(8)
        hdr_lay.addWidget(self._saved_lbl)
        hdr_lay.addStretch()
        outer.addWidget(hdr_container)

        # SETTINGS-1: search bar
        search_row = QFrame()
        _s.themed_ss(search_row, "QFrame {{ background:{BG_DARK}; border-bottom:1px solid {BORDER}; }}")
        search_lay = QHBoxLayout(search_row)
        search_lay.setContentsMargins(16, 6, 16, 6)
        search_lay.setSpacing(8)
        search_icon = QLabel("⌕")
        _s.themed_ss(search_icon, "font-size:12px; background:transparent; border:none; color:{TEXT_MUTED};")
        self._settings_search = QLineEdit()
        self._settings_search.setPlaceholderText("Search settings…")
        _s.themed_ss(self._settings_search, "QLineEdit {{ background:{BG_CARD}; color:{TEXT_PRIMARY}; border:1px solid {BORDER};"
            " border-radius:4px; padding:4px 8px; font-size:11px; }}"
            "QLineEdit:focus {{ border-color:{ACCENT}; }}")
        self._settings_search.textChanged.connect(self._on_search_changed)
        search_lay.addWidget(search_icon)
        search_lay.addWidget(self._settings_search, 1)
        outer.addWidget(search_row)

        # SETTINGS-CAT: category chip bar
        cat_row = QFrame()
        _s.themed_ss(cat_row, "QFrame {{ background:{BG_DARK}; border-bottom:1px solid {BORDER}; }}")
        cat_lay = QHBoxLayout(cat_row)
        cat_lay.setContentsMargins(16, 6, 16, 6)
        cat_lay.setSpacing(6)
        self._cat_btns: dict[str, QPushButton] = {}
        qs_cat = QSettings("NetSentinel", "NetSentinel")
        saved_cat = qs_cat.value("settings/last_category", "All", type=str)
        for chip_label in ["All", "Appearance", "Monitoring", "Alerts", "Integrations", "Advanced"]:
            btn = QPushButton(chip_label)
            btn.setCheckable(False)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(24)
            btn.setStyleSheet(self._chip_qss(chip_label == saved_cat))
            btn.clicked.connect(
                lambda _, lbl=chip_label: self._on_category_changed(lbl)
            )
            cat_lay.addWidget(btn)
            self._cat_btns[chip_label] = btn
        cat_lay.addStretch()
        outer.addWidget(cat_row)
        self._active_category = saved_cat

        self._settings_scroll = QScrollArea()
        self._settings_scroll.setWidgetResizable(True)
        self._settings_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._settings_scroll.setStyleSheet("background:transparent;")

        body = QWidget()
        body.setObjectName("contentArea")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 12, 20)
        bl.setSpacing(12)

        for builder, title, keywords in [
            (self._build_config_completeness_card, "Configuration Status",
             "setup npcap admin scan status network ready"),
            (self._build_integrations_card,        "Active Integrations",
             "modem mesh mqtt rest api speedtest ookla certificate service monitor"),
            (self._build_appearance_card,          "Appearance — Colour Theme",
             "theme arctic midnight obsidian abyss colour color dark light mode"),
            (self._build_display_card,             "Display",
             "compact rows density tooltips table font size"),
            (self._build_probe_targets_card,        "Probe Targets",
             "ping dns resolver https connectivity logger mainland china"),
            (self._build_scanning_card,            "Network Scanning",
             "subnet range timeout arp interval ping sweep"),
            (self._build_internet_plan_card,       "Internet plan: speed and data cap",
             "isp data cap monthly usage quota gb plan utilization speed mbps promised download"),
            (self._build_sched_scan_card,          "Scheduled Full Scan",
             "schedule automatic cron interval repeat timer"),
            (self._build_tray_card,                "Notifications & Tray",
             "email smtp toast webhook pushover ntfy telegram alert notify tray "
             "startup start automatically autostart log in login minimised minimized"),
            (self._build_plugin_marketplace_card,  "Plugin Marketplace",
             "plugin extension install hub community"),
            (self._build_shortcuts_card,           "Keyboard Shortcuts",
             "ctrl cmd keyboard hotkey shortcut key binding"),
            (self._build_health_card,              "App Health",
             "version update database log debug about"),
            (self._build_maintenance_card,         "Maintenance",
             "reset export import oui backup restore data"),
        ]:
            card = builder()
            # resolve category
            cat = "Advanced"  # default
            for _cat, _titles in self._CATEGORY_MAP.items():
                if title in _titles:
                    cat = _cat
                    break
            self._all_cards.append((card, title, keywords, cat))
            bl.addWidget(card)
        bl.addStretch()

        self._settings_scroll.setWidget(body)

        outer.addWidget(self._settings_scroll, 1)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        # Deferred to first show, not __init__ (RULE-WIN6): starting a
        # QThread during construction would outlive fixture teardown in
        # every unrelated test that constructs SettingsPage.
        if not self._autostart_query_started and hasattr(self, "_chk_startup"):
            self._autostart_query_started = True
            self._start_autostart_worker()

    # ── Search + dirty guard ─────────────────────────────────────────────────

    def _chip_qss(self, active: bool) -> str:
        """Category-chip QSS from live theme tokens (shape I — re-applied on refresh_theme,
        never registered with themed_ss because the applied state depends on selection)."""
        if active:
            return (
                f"QPushButton {{ font-size:11px; padding:3px 12px;"
                f" border:1px solid {_s.ACCENT}; border-radius:10px;"
                f" background:{_s.ACCENT}; color:{_s.WHITE}; }}"
                f"QPushButton:hover {{ background:{_s.ACCENT_LITE}; color:{_s.WHITE}; border-color:{_s.ACCENT_LITE}; }}"
                f"QPushButton:pressed {{ background:{_s.ACCENT_DARK}; color:{_s.WHITE}; border-color:{_s.ACCENT_DARK}; }}"
            )
        return (
            f"QPushButton {{ font-size:11px; padding:3px 12px;"
            f" border:1px solid {_s.BORDER}; border-radius:10px;"
            f" background:{_s.BG_CARD}; color:{_s.TEXT_MUTED}; }}"
            f"QPushButton:hover {{ border-color:{_s.ACCENT}; color:{_s.TEXT_PRIMARY}; }}"
            f"QPushButton:pressed {{ background:{_s.ACCENT}; color:{_s.WHITE}; border-color:{_s.ACCENT}; }}"
        )

    def _on_category_changed(self, label: str) -> None:
        self._active_category = label
        QSettings("NetSentinel", "NetSentinel").setValue("settings/last_category", label)
        for lbl, btn in self._cat_btns.items():
            btn.setStyleSheet(self._chip_qss(lbl == label))
        self._apply_visibility()

    def _apply_visibility(self) -> None:
        q = self._settings_search.text().strip().lower()
        for card, title, keywords, cat in self._all_cards:
            cat_ok = self._active_category == "All" or cat == self._active_category
            search_ok = len(q) < 3 or (q in title.lower() or q in keywords.lower())
            card.setVisible(cat_ok and search_ok)

    def _on_search_changed(self, text: str) -> None:
        self._apply_visibility()

    def show_card(self, title: str) -> bool:
        """Show the card titled ``title``: select its category, clear the search, and
        scroll to it. False (and no change) when no card has that title."""
        found = next(((card, cat) for card, t, _, cat in self._all_cards if t == title), None)
        if found is None:
            return False
        card, cat = found
        self._settings_search.setText("")
        self._on_category_changed(cat)
        self._settings_scroll.ensureWidgetVisible(card)
        # Again once the dialog has laid the cards out (RULE-WIN5: a parented timer).
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self._settings_scroll.ensureWidgetVisible(card))
        timer.timeout.connect(timer.deleteLater)
        timer.start(0)
        return True

    def refresh_theme(self) -> None:
        self._refresh_theme_swatches()
        for lbl, btn in self._cat_btns.items():
            btn.setStyleSheet(self._chip_qss(lbl == self._active_category))

    def _flash_saved(self) -> None:
        """Briefly show '✓ Saved' in the header — every settings handler that
        calls this has already persisted to QSettings on the line above."""
        existing = getattr(self, "_saved_timer", None)
        if existing is not None:
            try:
                existing.stop()
            except RuntimeError:
                pass  # already destroyed
        self._saved_lbl.setVisible(True)
        self._saved_timer = QTimer(self)
        self._saved_timer.setSingleShot(True)
        self._saved_timer.timeout.connect(lambda: self._saved_lbl.setVisible(False))
        self._saved_timer.start(2000)

    def _on_compact_toggled(self, checked: bool) -> None:
        QSettings("NetSentinel", "NetSentinel").setValue("display/compact_rows", checked)
        self._flash_saved()

    def _on_tooltip_toggled(self, checked: bool) -> None:
        QSettings("NetSentinel", "NetSentinel").setValue("display/tooltips_enabled", checked)
        self._flash_saved()

    # ── Probe Targets (PR #57) ────────────────────────────────────────────────

    def _build_probe_targets_card(self) -> QFrame:
        from modules.probe_settings import (
            DEFAULTS, ProbeSettingsError, load_probe_settings, parse_probe_settings,
            probe_settings_status, save_probe_settings, settings_fields,
        )

        card, layout = _card("Probe Targets")
        hint = QLabel("The destinations NetSentinel's connection checks, DNS benchmark, logging "
                      "and background monitoring test against. This does not change Windows "
                      "or router DNS.")
        hint.setWordWrap(True)
        _s.themed_ss(hint, "font-size:10px; color:{TEXT_MUTED}; background:transparent;")
        layout.addWidget(hint)
        file_status = probe_settings_status()
        file_note = QLabel(file_status.message)
        file_note.setWordWrap(True)
        _s.themed_ss(file_note, "font-size:11px; color:{AMBER}; background:transparent;")
        if file_status.detail:
            file_note.setToolTip(_s.safe_tooltip(file_status.detail))
        layout.addWidget(file_note)
        file_note.setVisible(not file_status.ok)
        inputs = {}
        labels = {
            "ping_hosts": "Ping hosts (comma-separated)",
            "tcp_hosts": "TCP / TLS hosts (comma-separated, port 443)",
            "dns_name": "DNS lookup hostname",
            "dns_servers": "Direct DNS resolvers (comma-separated IPv4)",
            "web_url": "Connection-check URL",
            "logger_http_url": "Logger HTTP-check URL",
            "extra_http_urls": "Additional HTTP checks (comma-separated)",
            "ipv6_ping_host": "IPv6 Ping address",
            "ipv6_fallback_host": "Dual-stack hostname (IPv4/IPv6 timing)",
            "download_url": "Quick download URL (blank disables this check)",
            "load_url": "Load test download URL (blank disables this check)",
            "public_ip_urls": "Public IP lookup URLs (comma-separated, plain IP response)",
            "leak_base_url": "DNS leak API base URL (blank disables this check)",
            "leak_domain": "DNS leak query zone (must match the API)",
        }

        advanced = QWidget()
        advanced_fields = QVBoxLayout(advanced)
        advanced_fields.setContentsMargins(0, 0, 0, 0)
        for index, (key, value) in enumerate(settings_fields(load_probe_settings()).items()):
            field = QLineEdit(value)
            field.setAccessibleName(labels[key])
            label = QLabel(labels[key])
            label.setBuddy(field)
            _s.themed_ss(label, "font-size:11px; color:{TEXT_PRIMARY}; background:transparent;")
            section = layout if index < 6 else advanced_fields
            section.addWidget(label)
            section.addWidget(field)
            inputs[key] = field

        toggle = QPushButton("Advanced destinations")
        toggle.setCheckable(True)
        advanced.hide()
        toggle.toggled.connect(advanced.setVisible)
        layout.addWidget(toggle)
        layout.addWidget(advanced)

        status = QLabel()
        status.setWordWrap(True)

        def show(text: str, token: str = "TEXT_MUTED") -> None:
            status.setText(text)
            _s.themed_ss(status, f"font-size:11px; color:{{{token}}}; background:transparent;")

        def reset():
            for key, value in settings_fields(DEFAULTS).items():
                inputs[key].setText(value)
            show("Defaults restored in the form. Select Save to apply.")

        def field_error(exc: ProbeSettingsError, verb: str = "Not saved") -> None:
            field_name = labels[exc.field].split(" (")[0]
            show(f"{verb}. {field_name}: {exc}", "RED")
            if advanced.isAncestorOf(inputs[exc.field]):
                toggle.setChecked(True)    # show the field the message names
            inputs[exc.field].setFocus()

        def save():
            try:
                settings = parse_probe_settings({k: v.text() for k, v in inputs.items()})
                save_probe_settings(settings)
            except ProbeSettingsError as exc:
                field_error(exc)
                return
            except OSError:
                show("Not saved: could not write the probe settings. Check that app data is "
                     "writable.", "RED")
                return
            else:
                file_note.hide()
                self._flash_saved()
                show("Saved. Checks you start and background monitoring use these targets "
                     "from their next run.")
                self.probe_settings_changed.emit(settings)

        row = QHBoxLayout()
        for label, action in (
            ("Reset defaults", reset),
            ("Save", save),
        ):
            button = QPushButton(label)
            button.clicked.connect(action)
            row.addWidget(button)
        layout.addLayout(row)

        # "Test these targets" (audit B1): probes the form's unsaved values off the GUI
        # thread; ui/pages/settings_probe_check.py handles the click and the rows.
        test_row = QHBoxLayout()
        test_btn = QPushButton(TEST_LABEL)
        test_btn.clicked.connect(self._on_probe_check_clicked)
        test_row.addWidget(test_btn)
        # "Use this network's DNS servers" (audit B3a): fills the DNS field, unsaved.
        dns_btn = QPushButton(SYSTEM_DNS_LABEL)
        dns_btn.clicked.connect(self._on_system_dns_clicked)
        test_row.addWidget(dns_btn)
        test_row.addStretch()
        layout.addLayout(test_row)
        layout.addWidget(status)
        rows_box = QWidget()
        rows_lay = QVBoxLayout(rows_box)
        rows_lay.setContentsMargins(0, 0, 0, 0)
        rows_lay.setSpacing(2)
        layout.addWidget(rows_box)

        self._probe_inputs = inputs
        self._probe_show = show
        self._probe_field_error = field_error
        self._probe_test_btn = test_btn
        self._probe_dns_btn = dns_btn
        self._probe_rows_box = rows_box
        self._probe_rows = []
        return card

    # ── Internet Plan (S6-4) ──────────────────────────────────────────────────

    def _build_internet_plan_card(self) -> QFrame:
        """The plan's promised download speed — Speed Test, Network Grade and the ISP
        report compare against it (step 3c) — and the monthly data cap for the home page
        Usage Insights card (S6-4)."""
        card, bl = _card("Internet plan: speed and data cap")
        desc = QLabel(
            "Promised download speed: Speed Test, Network Grade and the ISP report compare "
            "your results with it. Monthly data cap: shows plan utilization on the home "
            "page Usage Insights card. Leave either at 0 to hide that comparison."
        )
        desc.setWordWrap(True)
        _s.themed_ss(desc, "font-size:10px; color:{TEXT_MUTED}; background:transparent;")
        bl.addWidget(desc)

        row = QHBoxLayout()
        lbl = QLabel("Monthly data cap:")
        _s.themed_ss(lbl, "font-size:11px; color:{TEXT_PRIMARY}; background:transparent;")
        self._plan_cap_spin = QDoubleSpinBox()
        self._plan_cap_spin.setRange(0, 100_000)
        self._plan_cap_spin.setDecimals(0)
        self._plan_cap_spin.setSuffix(" GB")
        qs = QSettings("NetSentinel", "NetSentinel")
        self._plan_cap_spin.setValue(qs.value("traffic/monthly_cap_gb", 0.0, type=float))
        self._plan_cap_spin.valueChanged.connect(self._on_monthly_cap_changed)
        row.addWidget(lbl)
        row.addWidget(self._plan_cap_spin)
        row.addStretch()
        bl.addLayout(row)

        speed_row = QHBoxLayout()
        speed_lbl = QLabel("Promised download speed:")
        _s.themed_ss(speed_lbl, "font-size:11px; color:{TEXT_PRIMARY}; background:transparent;")
        self._plan_speed_spin = QDoubleSpinBox()
        self._plan_speed_spin.setRange(0, 100_000)
        self._plan_speed_spin.setDecimals(0)
        self._plan_speed_spin.setSuffix(" Mbps")
        self._plan_speed_spin.setValue(qs.value("traffic/plan_speed_mbps", 0.0, type=float))
        self._plan_speed_spin.valueChanged.connect(self._on_plan_speed_changed)
        speed_row.addWidget(speed_lbl)
        speed_row.addWidget(self._plan_speed_spin)
        speed_row.addStretch()
        bl.addLayout(speed_row)
        return card

    def _on_monthly_cap_changed(self, value: float) -> None:
        QSettings("NetSentinel", "NetSentinel").setValue("traffic/monthly_cap_gb", value)
        self._flash_saved()

    def _on_plan_speed_changed(self, value: float) -> None:
        QSettings("NetSentinel", "NetSentinel").setValue("traffic/plan_speed_mbps", value)
        self._flash_saved()
