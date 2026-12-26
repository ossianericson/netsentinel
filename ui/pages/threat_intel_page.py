"""
ThreatIntelPage — Threat Intelligence Feed page (item 7).

Layout:
  • KPI tiles: Total Indicators, Addresses on the lists, Domains on the lists, Last Updated
  • Consent / AbuseIPDB settings card (API key stored in OS keychain)
  • Manual IP lookup card
  • Blocklist table: Indicator / Type / Categories / Source / Confidence / Last Seen
  • Toolbar: Refresh Feeds, Load from Cache, Export

All secrets (AbuseIPDB API key) stored in OS keychain (RULE 22-A).
All colours from ui/styles.py.
No blocking I/O on the main thread (all network ops in workers).
"""

from __future__ import annotations

import ipaddress
import logging
import time
from datetime import datetime
from typing import Optional

from PyQt6.QtCore import Qt, QSettings, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from modules.threat_intel import (
    AbuseIpDbResult, ThreatEntry, ThreatIntelDB, feed_summary, lookup_verdict, newest_saved_list,
)
from workers.threat_intel_worker import AbuseIpDbWorker, ThreatFeedRefreshWorker
from ui.widgets.skeleton import clear_skeleton_rows, insert_skeleton_rows
from ui.tabs_helpers import _make_scroll_area
from ui.tabs_helpers import _table as _make_table
from ui import styles as _s
from ui import worker_error_catalogue as WE
from ui.error_display import (
    record_worker_error, secret_not_kept, show_worker_error, worker_error_text,
)
from ui.pages.notif_channel_panels import _load_secret, _save_secret

log = logging.getLogger(__name__)

_KR_ABUSE_API = "threat/abuseipdb_key"   # in the OS keychain (RULE 22-A)


# ── UI helpers ────────────────────────────────────────────────────────────────

def _cell(text: str, align=Qt.AlignmentFlag.AlignLeft) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
    item.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
    return item


def _make_kpi(label: str, value: str, color: str = "ACCENT") -> QFrame:
    frame = QFrame()
    frame.setFixedHeight(60)
    _s.themed_ss(frame, lambda tk=color: (
        f"QFrame {{ background:{_s.BG_CARD}; border:1px solid {_s.BORDER};"
        f" border-left:3px solid {getattr(_s, tk)}; }}"
    ))
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(10, 6, 10, 6)
    lay.setSpacing(2)
    lbl = QLabel(label.upper())
    _s.themed_ss(lbl, "font-size:9px; font-weight:bold; color:{TEXT_SECONDARY}; border:none;")
    val = QLabel(value)
    val.setObjectName("kpi_value")
    _s.themed_ss(val, "font-size:22px; font-weight:bold; color:{TEXT_PRIMARY}; border:none;")
    lay.addWidget(lbl)
    lay.addWidget(val)
    return frame


def _card_frame(title: str) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    _s.themed_ss(frame, "QFrame {{ background:{BG_CARD}; border:1px solid {BORDER}; }}")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    hdr = QLabel(f"  {title}")
    hdr.setFixedHeight(32)
    _s.themed_ss(hdr, "font-size:13px; font-weight:bold; color:{TEXT_PRIMARY};"
        " border-bottom:1px solid {CARD_HDR_BORDER}; background:{BG_CARD};")
    lay.addWidget(hdr)
    return frame, lay


def _primary_btn(text: str) -> QPushButton:
    b = QPushButton(text)
    b.setFixedHeight(30)
    _s.themed_ss(b, "QPushButton {{ background:{ACCENT}; color:{WHITE}; font-size:12px;"
        " font-weight:bold; border:none; border-radius:4px; padding:0 14px; }}"
        "QPushButton:hover {{ background:{ACCENT_DARK}; }}"
        "QPushButton:disabled {{ background:{BTN_DISABLED_BORDER}; color:{INPUT_PLACEHOLDER}; }}"
        "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
    return b


def _secondary_btn(text: str) -> QPushButton:
    b = QPushButton(text)
    b.setFixedHeight(30)
    _s.themed_ss(b, "QPushButton {{ background:{BG_CARD}; color:{ACCENT}; font-size:12px;"
        " border:1px solid {ACCENT}; border-radius:4px; padding:0 14px; }}"
        "QPushButton:hover {{ background:{BG_HOVER}; }}"
        "QPushButton:disabled {{ background:{BG_DARK}; color:{INPUT_PLACEHOLDER}; border-color:{BTN_DISABLED_BORDER}; }}"
        "QPushButton:pressed {{ color:{ACCENT}; }}")
    return b


# ── Page ─────────────────────────────────────────────────────────────────────

class ThreatIntelPage(QWidget):
    """Threat Intelligence Feed — IP/domain blocklist with AbuseIPDB lookup."""

    entries_updated     = pyqtSignal(list)  # emitted after each feed load with list[ThreatEntry]
    show_on_map         = pyqtSignal(str)   # emitted when user picks "Show on Geolocation Map"
    scan_requested      = pyqtSignal()      # emitted by empty-state CTA to trigger feed refresh
    show_in_connections = pyqtSignal(str)   # IP → navigate to Connections + filter
    scan_complete       = pyqtSignal()      # emitted when a feed load cycle finishes
    scan_error          = pyqtSignal(str)   # emitted when a feed refresh fails (F-80)
    scan_not_testable   = pyqtSignal(str)   # emitted when every feed failed with no cached fallback (Sprint 5b B)
    scan_started        = pyqtSignal()      # emitted when a live feed refresh begins (Sprint 5b B)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._db: Optional[ThreatIntelDB] = None
        self._refresh_worker: Optional[ThreatFeedRefreshWorker] = None
        self._abuse_worker:   Optional[AbuseIpDbWorker]          = None
        self._last_updated = ""
        self._popover = None
        self._threat_entries: list = []
        # STARTUP-PERF: _load_cache() runs in __init__ so the data (and the
        # entries_updated signal the geo map depends on) is ready eagerly, but
        # painting up to _MAX_TABLE_ROWS QTableWidgetItems (~120 ms) is pointless
        # while the page is hidden. Defer the actual table fill to first show.
        self._first_shown = False
        self._pending_table_fill = False
        self._threat_timer = QTimer(self)
        self._threat_timer.setSingleShot(True)
        self._threat_timer.setInterval(200)
        self._threat_timer.timeout.connect(self._apply_threat_filter)
        self._setup_ui()
        self._restore_settings()
        # Try to load from local cache on startup (non-blocking — happens immediately)
        self._load_cache()

    def set_popover(self, popover) -> None:
        self._popover = popover

    def showEvent(self, event) -> None:  # noqa: N802
        """Populate the indicator table the first time the page is shown.

        STARTUP-PERF: the (potentially 5,000-row) table fill is deferred out of
        the __init__ cache load into the first real show so it never blocks
        Dashboard construction / first paint.
        """
        super().showEvent(event)
        if not self._first_shown:
            self._first_shown = True
            if self._pending_table_fill:
                self._pending_table_fill = False
                self._apply_threat_filter()

    # ── UI construction ───────────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        # Scrolls rather than cutting its bottom off when the page is short (Tips open).
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        inner = QWidget()
        outer.addWidget(_make_scroll_area(inner))
        root = QVBoxLayout(inner)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        # Title
        from ui.widgets.page_header import PageHeaderBar
        _hdr = PageHeaderBar("Threat Intelligence", subtitle="Threat blocklists, and a reputation check for any IP you choose.")
        _hdr.show_first_visit_banner(
            "threat_intel",
            "A match means the address you checked is on a threat blocklist. If it came "
            "from one of your devices' connections, investigate that device — don't assume "
            "it's a false positive.",
        )
        root.addWidget(_hdr)

        _ti_sub = QLabel(
            "Known-bad IPs and domains from community threat feeds — "
            "enable AbuseIPDB for live lookups against active connections."
        )
        _s.themed_ss(_ti_sub, "font-size:11px; color:{TEXT_SECONDARY}; background:transparent;")
        root.addWidget(_ti_sub)

        # KPI row
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        self._kpi_total   = _make_kpi("Total Indicators", "—")
        # Not "blocked", and not in red: the app compares addresses with these lists, it blocks nothing.
        self._kpi_ips     = _make_kpi("Addresses on the lists", "—")
        self._kpi_domains = _make_kpi("Domains on the lists",   "—")
        self._kpi_updated = _make_kpi("Last Updated",     "—", "GREEN")
        for w in (self._kpi_total, self._kpi_ips, self._kpi_domains, self._kpi_updated):
            kpi_row.addWidget(w)
        kpi_row.addStretch()
        root.addLayout(kpi_row)

        # Settings / consent card
        root.addWidget(self._build_settings_card())

        # Manual lookup card
        root.addWidget(self._build_lookup_card())

        # Toolbar
        tb = QHBoxLayout()
        tb.setSpacing(6)
        self._refresh_btn = _primary_btn("Update Feeds")
        self._refresh_btn.clicked.connect(self._run_refresh)
        self._cache_btn   = _secondary_btn("Load from Cache")
        self._cache_btn.clicked.connect(self._load_cache)
        self._status_lbl  = QLabel("Loading from local cache…")
        _s.themed_ss(self._status_lbl, "font-size:11px; color:{TEXT_SECONDARY};")

        self._threat_search = QLineEdit()
        self._threat_search.setPlaceholderText("Filter by IP, category or feed…")
        self._threat_search.setFixedHeight(28)
        self._threat_search.setFixedWidth(220)
        _s.themed_ss(self._threat_search, "QLineEdit {{ border:1px solid {BORDER}; border-radius:3px; padding:0 6px;"
            " font-size:11px; color:{TEXT_PRIMARY}; background:{BG_CARD}; }}"
            "QLineEdit:focus {{ border-color:{ACCENT}; }}")
        self._threat_search.textChanged.connect(lambda: self._threat_timer.start())

        self._threat_match_lbl = QLabel("")
        _s.themed_ss(self._threat_match_lbl, "font-size:10px; color:{TEXT_SECONDARY};")

        tb.addWidget(self._refresh_btn)
        tb.addWidget(self._cache_btn)
        tb.addStretch()
        tb.addWidget(self._threat_search)
        tb.addWidget(self._threat_match_lbl)
        root.addLayout(tb)
        # Its own full-width row: a feed refresh names each stale feed and why, which
        # does not fit beside the buttons and the filter box (RULE-UI2).
        self._status_lbl.setWordWrap(True)
        root.addWidget(self._status_lbl)

        # Blocklist table card
        bl_card, bl_lay = _card_frame("Threat Indicators")
        self._table = _make_table(
            ["Indicator", "Type", "Categories", "Source", "Confidence", "Last Seen", "Actions"]
        )
        self._table.horizontalHeader().setSectionResizeMode(
            6, QHeaderView.ResizeMode.Fixed
        )
        self._table.setColumnWidth(6, 100)
        self._table.setColumnWidth(3, 125)   # "Emerging Threats", the longest feed name
        self._table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._on_table_context_menu)
        bl_lay.addWidget(self._table)
        # Empty state shown when no blocklist data is loaded
        self._empty_lbl = QWidget()
        _el_lay = QVBoxLayout(self._empty_lbl)
        _el_lay.setContentsMargins(32, 32, 32, 32)
        _el_lay.addStretch()   # centred by stretches: a centred layout clips the wrapped line (RULE-UI2)
        _el_icon = QLabel("◆")
        _el_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _el_icon.setStyleSheet(
            f"font-size:30px; background:transparent; border:none;"
        )
        _el_head = QLabel("No threat data loaded")
        _el_head.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _s.themed_ss(_el_head, "font-size:13px; font-weight:bold; color:{TEXT_PRIMARY};"
            " background:transparent; border:none;")
        _el_sub = QLabel("Download the threat feeds, then check any IP address against them.")
        _el_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _el_sub.setWordWrap(True)
        _s.themed_ss(_el_sub, "font-size:11px; color:{TEXT_SECONDARY}; background:transparent; border:none;")
        _el_cta = QPushButton("Update Feeds")
        _el_cta.setFixedHeight(28)
        _el_cta.setCursor(Qt.CursorShape.PointingHandCursor)
        _s.themed_ss(_el_cta, "QPushButton {{ background:{ACCENT}; color:{WHITE}; border:none;"
            " border-radius:4px; font-size:11px; font-weight:600; padding:0 16px; }}"
            "QPushButton:hover {{ background:{ACCENT_DARK}; color:{WHITE}; }}"
            "QPushButton:pressed {{ background:{ACCENT}; color:{WHITE}; }}")
        _el_cta.clicked.connect(self._run_refresh)
        _el_cta.clicked.connect(self.scan_requested.emit)
        _el_lay.addWidget(_el_icon)
        _el_lay.addWidget(_el_head)
        _el_lay.addSpacing(4)
        _el_lay.addWidget(_el_sub)
        _el_lay.addSpacing(10)
        _el_row = QHBoxLayout()
        _el_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _el_row.addWidget(_el_cta)
        _el_lay.addLayout(_el_row)
        _el_lay.addStretch()
        bl_lay.addWidget(self._empty_lbl)
        root.addWidget(bl_card, stretch=1)

    def _build_settings_card(self) -> QWidget:
        card, lay = _card_frame("AbuseIPDB Integration (Optional)")
        body = QWidget()
        _s.themed_ss(body, "background:{BG_CARD};")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(16, 10, 16, 12)
        bl.setSpacing(6)

        self._consent_chk = QCheckBox(
            "Enable real-time AbuseIPDB lookups for public IPs during manual checks"
        )
        _s.themed_ss(self._consent_chk, "QCheckBox{{ color:{TEXT_PRIMARY}; font-size:11px; }}")
        self._consent_chk.stateChanged.connect(self._save_settings)
        bl.addWidget(self._consent_chk)

        key_row = QHBoxLayout()
        key_row.setSpacing(8)
        key_lbl = QLabel("AbuseIPDB API Key:")
        key_lbl.setFixedWidth(150)
        _s.themed_ss(key_lbl, "color:{TEXT_SECONDARY}; font-size:11px;")
        self._api_key_field = QLineEdit()
        self._api_key_field.setEchoMode(QLineEdit.EchoMode.Password)
        self._api_key_field.setPlaceholderText("Paste your API v2 key here")
        self._api_key_field.setFixedHeight(26)
        _s.themed_ss(self._api_key_field, "QLineEdit {{ border:1px solid {BORDER}; border-radius:2px; padding:0 6px;"
            " font-size:11px; color:{TEXT_PRIMARY}; background:{BG_CARD}; }}"
            "QLineEdit:focus {{ border-color:{ACCENT}; }}")
        self._api_key_field.editingFinished.connect(self._save_settings)
        key_row.addWidget(key_lbl)
        key_row.addWidget(self._api_key_field, 1)
        bl.addLayout(key_row)

        note = QLabel(
            "The API key is stored in the OS keychain (never in files or settings). "
            "Free tier: 1,000 checks/day. Register at abuseipdb.com. "
            "Only public IP addresses are ever sent — private addresses are always excluded."
        )
        note.setWordWrap(True)
        _s.themed_ss(note, "color:{TEXT_SECONDARY}; font-size:10px;")
        bl.addWidget(note)

        lay.addWidget(body)
        return card

    def _build_lookup_card(self) -> QWidget:
        card, lay = _card_frame("Manual IP Lookup")
        body = QWidget()
        _s.themed_ss(body, "background:{BG_CARD};")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(16, 10, 16, 12)
        bl.setSpacing(6)

        row = QHBoxLayout()
        row.setSpacing(8)
        self._lookup_field = QLineEdit()
        self._lookup_field.setPlaceholderText("Enter an IP address to check")
        self._lookup_field.setFixedHeight(30)
        self._lookup_field.setFixedWidth(240)
        _s.themed_ss(self._lookup_field, "QLineEdit {{ border:1px solid {BORDER}; border-radius:4px; padding:0 8px;"
            " font-size:11px; color:{TEXT_PRIMARY}; background:{BG_CARD}; }}"
            "QLineEdit:focus {{ border-color:{ACCENT}; }}")
        self._lookup_field.returnPressed.connect(self._run_lookup)

        self._lookup_btn = _primary_btn("Check IP")
        self._lookup_btn.clicked.connect(self._run_lookup)

        self._lookup_result = QLabel("—")
        self._lookup_result.setWordWrap(True)
        _s.themed_ss(self._lookup_result, "font-size:11px; color:{TEXT_PRIMARY};")

        row.addWidget(self._lookup_field)
        row.addWidget(self._lookup_btn)
        row.addWidget(self._lookup_result, 1)
        bl.addLayout(row)

        lay.addWidget(body)
        return card

    # ── Settings persistence ──────────────────────────────────────────────────

    def _save_settings(self) -> None:
        qs = QSettings("NetSentinel", "NetSentinel")
        qs.setValue("threat/abuseipdb_enabled", self._consent_chk.isChecked())
        key = self._api_key_field.text()
        if key == self._known_key:
            return  # not typed now: an empty field can also mean that the keychain did not answer
        self._known_key = key
        if not _save_secret(_KR_ABUSE_API, key):
            secret_not_kept("The AbuseIPDB key")

    def _restore_settings(self) -> None:
        qs = QSettings("NetSentinel", "NetSentinel")
        # The key first: ticking the box saves the page, and with the field still empty that
        # deleted the stored key at every start.
        self._known_key = _load_secret(_KR_ABUSE_API)
        self._api_key_field.setText(self._known_key)
        self._consent_chk.setChecked(
            qs.value("threat/abuseipdb_enabled", False, type=bool)
        )

    # ── Context menu ─────────────────────────────────────────────────────────

    def _on_table_context_menu(self, pos) -> None:
        row = self._table.rowAt(pos.y())
        if row < 0:
            return
        indicator_item = self._table.item(row, 0)
        itype_item     = self._table.item(row, 1)
        if indicator_item is None:
            return
        indicator = indicator_item.text()
        itype     = itype_item.text() if itype_item else ""

        menu = QMenu(self)
        _s.themed_ss(menu, "QMenu {{ background:{BG_CARD}; color:{TEXT_PRIMARY}; border:1px solid {BORDER};"
            " font-size:11px; }}"
            "QMenu::item:selected {{ background:{ACCENT}; color:{WHITE}; }}"
            "QMenu::separator {{ height:1px; background:{BORDER}; margin:2px 0; }}")

        if itype == "ip":
            act_map = menu.addAction("◆  Show on Geolocation Map")
            act_map.triggered.connect(lambda: self.show_on_map.emit(indicator))
            act_conns = menu.addAction(f"◆  Find {indicator} in Active Connections")
            act_conns.triggered.connect(
                lambda _=False, ip=indicator: self.show_in_connections.emit(ip)
            )
            if self._popover:
                act_device = menu.addAction(f"Device Info — {indicator}")
                act_device.triggered.connect(
                    lambda _=False, ip=indicator: self._show_device_info(ip)
                )
            menu.addSeparator()

        act_copy = menu.addAction("📋  Copy Indicator")
        act_copy.triggered.connect(lambda: QApplication.clipboard().setText(indicator))

        if itype == "ip":
            act_check = menu.addAction("🔎  Check IP (AbuseIPDB)")
            act_check.triggered.connect(lambda: self._check_ip_from_menu(indicator))
            act_open = menu.addAction("↗  Open in AbuseIPDB")
            _ind_url = indicator
            act_open.triggered.connect(
                lambda _=False, ip=_ind_url: __import__("webbrowser").open(
                    f"https://www.abuseipdb.com/check/{ip}"
                )
            )

        menu.addSeparator()
        act_export = menu.addAction("↓  Export Row")
        act_export.triggered.connect(lambda: self._export_row(row))
        menu.addSeparator()
        act_fix = menu.addAction("How to Fix")
        _ind, _it = indicator, itype
        act_fix.triggered.connect(lambda: self._show_threat_fix(_ind, _it))

        menu.exec(self._table.viewport().mapToGlobal(pos))

    def _show_threat_fix(self, indicator: str, itype: str) -> None:
        from PyQt6.QtWidgets import QMessageBox
        if itype == "ip":
            msg = (
                f"<b>{indicator}</b> is flagged as a malicious IP.<br><br>"
                "<b>Steps to investigate:</b><br>"
                "1. Open <b>Active Connections</b> and search for this IP to identify "
                "which process or device contacted it.<br>"
                "2. Block this IP at your firewall or router.<br>"
                "3. If contacted by a workstation, run an antimalware scan on that machine.<br>"
                "4. Check <b>AbuseIPDB</b> (right-click → Check IP) for more context.<br>"
                "5. Review the <b>Inventory Changes</b> page for any new/unknown devices."
            )
        elif itype == "domain":
            msg = (
                f"<b>{indicator}</b> is flagged as a malicious domain.<br><br>"
                "<b>Steps to investigate:</b><br>"
                "1. Check your DNS logs or router DHCP leases to identify which device "
                "resolved this domain.<br>"
                "2. Add the domain to your DNS blocklist (Pi-hole, pfBlockerNG, etc.).<br>"
                "3. Scan the device with an antimalware tool.<br>"
                "4. Consider rotating any credentials used on that device."
            )
        else:
            msg = (
                f"<b>{indicator}</b> is flagged in the threat intelligence feed.<br><br>"
                "Identify which device on your network encountered this indicator, "
                "then block it at your firewall and scan the affected device."
            )
        QMessageBox.information(self, "How to Fix", msg)

    def _show_device_info(self, ip: str) -> None:
        if self._popover:
            from PyQt6.QtGui import QCursor
            self._popover.show_for(ip, QCursor.pos())

    def _check_ip_from_menu(self, ip: str) -> None:
        self._lookup_field.setText(ip)
        self._run_lookup()

    def _export_row(self, row: int) -> None:
        cols = self._table.columnCount()
        headers = [self._table.horizontalHeaderItem(c).text() for c in range(cols)]
        values  = [(self._table.item(row, c) or QTableWidgetItem("")).text()
                   for c in range(cols)]
        text = "\t".join(headers) + "\n" + "\t".join(values)
        QApplication.clipboard().setText(text)

    # ── Public API ────────────────────────────────────────────────────────────

    def check_ip(self, ip: str) -> None:
        """Pre-fill and trigger an AbuseIPDB lookup (called from other pages)."""
        self._lookup_field.setText(ip)
        self._run_lookup()

    def focus_on_host(self, ip: str) -> None:
        """Pre-filter the threat feed table to this IP (called from CVE Tracker)."""
        if ip and ip not in ("—", ""):
            self._threat_search.setText(ip)

    # ── Feed operations ───────────────────────────────────────────────────────

    def _load_cache(self) -> None:
        """Load from local cache files without downloading."""
        try:
            db = ThreatIntelDB.from_cache()
            self._on_db_ready(db, from_cache=True)
        except Exception as e:
            log.warning("Threat intel cache load failed: %s", e)
            self._status_lbl.setText(
                "No cached threat feed found — click Refresh to download the latest data."
            )

    def _run_refresh(self) -> None:
        if self._refresh_worker and self._refresh_worker.isRunning():
            return
        self.scan_started.emit()
        self._refresh_btn.setEnabled(False)
        self._refresh_btn.setText("Running…")
        self._cache_btn.setEnabled(False)
        self._status_lbl.setText("Downloading threat feeds…")
        insert_skeleton_rows(self._table, count=8)
        # QThread.start() is deferred to the next event-loop iteration rather
        # than called synchronously inside this clicked-signal handler. On
        # Windows, clicked fires while Qt is still inside the native
        # WM_LBUTTONUP dispatch; starting a new native thread from within that
        # synchronous input dispatch reproducibly triggered a Windows COM/RPC
        # reentrancy fault (0x8001010d, RPC_E_CANTCALLOUT_ININPUTSYNCCALL) that
        # froze the UI until the feed download finished. A zero-delay parented
        # QTimer (RULE-WIN5) lets WM_LBUTTONUP return to Windows first.
        _t = QTimer(self)
        _t.setSingleShot(True)
        _t.timeout.connect(self._start_refresh_worker)
        _t.start(0)

    def _start_refresh_worker(self) -> None:
        self._refresh_worker = ThreatFeedRefreshWorker()
        self._refresh_worker.progress.connect(self._status_lbl.setText)
        self._refresh_worker.result_ready.connect(self._on_refresh_done)
        self._refresh_worker.error.connect(self._on_refresh_error)
        self._refresh_worker.start()

    def _on_refresh_done(self, db: ThreatIntelDB) -> None:
        self._refresh_btn.setEnabled(True)
        self._refresh_btn.setText("Update Feeds")
        self._cache_btn.setEnabled(True)
        self._on_db_ready(db, from_cache=False)

    def _on_refresh_error(self, msg: str) -> None:
        self._refresh_btn.setEnabled(True)
        self._refresh_btn.setText("Update Feeds")
        self._cache_btn.setEnabled(True)
        show_worker_error(self._status_lbl, msg, WE.THREAT_FEED_REFRESH)
        self.scan_error.emit(msg)

    def _on_db_ready(self, db: ThreatIntelDB, from_cache: bool = False) -> None:
        self._db = db
        # When the lists were downloaded, not when this page read them.
        epoch = newest_saved_list() if from_cache else time.time()
        self._last_updated = "Never"
        if epoch > 0:
            saved = datetime.fromtimestamp(epoch)
            today = saved.date() == datetime.now().date()
            self._last_updated = saved.strftime("%H:%M" if today else "%Y-%m-%d")
        self._threat_entries = db.all_entries()
        self._populate_kpis(self._threat_entries)
        self._apply_threat_filter()
        source_label = "cache" if from_cache else "feeds"
        status = (f"{len(db)} indicator(s) loaded from {source_label}. "
                  f"Last updated {self._last_updated}.")
        missing = "" if from_cache else feed_summary(db.feeds)
        if not from_cache and len(db) == 0:
            # Nothing downloaded and nothing saved: the result is unknown, not clean (RULE-SURF1).
            reason = next((f.reason for f in db.feeds if f.reason), "")
            status = ("Could not test: no threat feed could be downloaded from this network "
                      f"and none has a saved copy, so no indicators are current. {reason}").strip()
            colour = "VIOLET"
        elif from_cache and len(db) == 0:
            status = ("No threat list on this PC yet. Click Update Feeds to download the public "
                      "lists of dangerous addresses.")
            colour = "TEXT_SECONDARY"
        elif missing:
            status = f"{status} {missing}"
            colour = "AMBER"
        else:
            colour = "TEXT_SECONDARY"
        self._status_lbl.setText(status)
        _s.themed_ss(self._status_lbl, "font-size:11px; color:{%s};" % colour)
        self.entries_updated.emit(self._threat_entries)
        if not from_cache and len(db) == 0:
            # _fetch_one_feed() already falls back to a stale local cache file
            # on download failure, so a truly empty combined list from a LIVE
            # refresh means every feed failed AND none had cached data --
            # public OSINT blocklists always carry entries when reachable, so
            # this is a coverage gap, not a genuine "0 threats today" result.
            self.scan_not_testable.emit(
                "Every threat feed failed to download and none had cached data — "
                "this scan cannot confirm whether any indicators are current."
            )
        else:
            self.scan_complete.emit()

    # ── Table population ──────────────────────────────────────────────────────

    def _populate_kpis(self, entries: list) -> None:
        ip_count     = sum(1 for e in entries if e.itype == "ip")
        domain_count = sum(1 for e in entries if e.itype == "domain")

        def _set_kpi(frame: QFrame, value: str) -> None:
            frame.findChild(QLabel, "kpi_value").setText(value)

        _set_kpi(self._kpi_total,   str(len(entries)))
        _set_kpi(self._kpi_ips,     str(ip_count))
        _set_kpi(self._kpi_domains, str(domain_count))
        _set_kpi(self._kpi_updated, self._last_updated or "—")

    def _apply_threat_filter(self) -> None:
        q = self._threat_search.text().strip().lower()
        if q:
            visible = [
                e for e in self._threat_entries
                if q in e.indicator.lower()
                or q in ", ".join(e.categories).lower()
                or q in e.source.lower()
            ]
        else:
            visible = self._threat_entries

        total = len(self._threat_entries)
        if q:
            self._threat_match_lbl.setText(f"{len(visible)} / {total}")
        else:
            self._threat_match_lbl.setText("")

        # While the page has never been shown (e.g. the startup cache load),
        # skip the expensive table population and flag it for the first show.
        # KPIs, match label, and the entries_updated signal are already updated.
        if not self._first_shown:
            self._pending_table_fill = True
            return

        self._fill_table(visible)

    # Maximum rows rendered in the table at one time.  Feeds with 50k+ entries
    # can take 20-26 s to populate — capping prevents main-thread freeze.
    _MAX_TABLE_ROWS = 5_000

    def _fill_table(self, entries: list) -> None:
        clear_skeleton_rows(self._table)
        self._table.setRowCount(0)
        self._table.setSortingEnabled(False)

        if not entries and not self._threat_entries:
            self._empty_lbl.show()
            return

        self._empty_lbl.hide()
        display = entries[: self._MAX_TABLE_ROWS]
        if len(entries) > self._MAX_TABLE_ROWS:
            self._status_lbl.setText(
                f"Showing first {self._MAX_TABLE_ROWS:,} of {len(entries):,} indicators"
                " — use the filter to narrow results."
            )
        # One insert for every row: insertRow() per row revisits every cell widget
        # already placed, so the fill was O(n²) — 18 s for 5,000 rows (RULE-PERF1).
        self._table.setRowCount(len(display))
        for row, entry in enumerate(display):
            self._table.setItem(row, 0, _cell(entry.indicator))

            type_item = _cell(entry.itype.upper(), Qt.AlignmentFlag.AlignCenter)
            type_item.setForeground(QColor(_s.RED if entry.itype == "ip" else _s.AMBER))
            self._table.setItem(row, 1, type_item)

            self._table.setItem(row, 2, _cell(", ".join(entry.categories)))
            self._table.setItem(row, 3, _cell(entry.source))

            conf_item = _cell(str(entry.confidence), Qt.AlignmentFlag.AlignCenter)
            if entry.confidence >= 80:
                conf_item.setForeground(QColor(_s.RED))
            elif entry.confidence >= 50:
                conf_item.setForeground(QColor(_s.AMBER))
            else:
                conf_item.setForeground(QColor(_s.TEXT_SECONDARY))
            self._table.setItem(row, 4, conf_item)

            self._table.setItem(row, 5, _cell(entry.last_seen or "—"))

            # Inline "View on map →" action button for IP indicators
            if entry.itype == "ip":
                _map_btn = QPushButton("View on map →")
                _map_btn.setFlat(True)
                _map_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                _s.themed_ss(_map_btn, "QPushButton {{ color:{ACCENT}; font-size:10px; background:transparent;"
                    " border:none; padding:0 4px; }}"
                    "QPushButton:hover {{ color:{ACCENT_DARK}; background:transparent; }}"
                    "QPushButton:pressed {{ color:{ACCENT_DARK}; background:transparent; }}")
                _ind = entry.indicator
                _map_btn.clicked.connect(
                    lambda _c=False, ip=_ind: self.show_on_map.emit(ip)
                )
                self._table.setCellWidget(row, 6, _map_btn)
            else:
                self._table.setItem(row, 6, _cell(""))

        self._table.setSortingEnabled(True)
        self._table.sortByColumn(4, Qt.SortOrder.DescendingOrder)

    # ── Manual lookup ─────────────────────────────────────────────────────────

    def _run_lookup(self) -> None:
        ip = self._lookup_field.text().strip()
        try:
            ipaddress.ip_address(ip)
        except ValueError:
            # Without this, "example.com: not in local blocklist" sounded like all clear.
            wrong = f"{ip} is not an IP address. " if ip else ""
            self._lookup_result.setTextFormat(Qt.TextFormat.PlainText)
            self._lookup_result.setText(f"⚠  {wrong}Type one here, for example 203.0.113.5.")
            self._lookup_field.setFocus()
            return

        # First check local DB
        local_hit: Optional[ThreatEntry] = None
        if self._db:
            local_hit = self._db.check_ip(ip)

        if local_hit:
            # Worded by confidence, same bands as the feed table: a NetAPI honeypot hit
            # (60) reads "Suspicious", not like a Feodo C2 (90).
            verdict = lookup_verdict(local_hit)
            colour = {"threat": _s.RED, "suspicious": _s.AMBER}.get(
                verdict.level, _s.TEXT_SECONDARY)
            self._lookup_result.setText(
                f"<b style='color:{colour}'>{verdict.label}</b> — found in {local_hit.source}: "
                f"{verdict.reason} (confidence: {local_hit.confidence}%)"
            )
            self._lookup_result.setTextFormat(Qt.TextFormat.RichText)
        else:
            self._lookup_result.setText(f"{ip}: not in local blocklist.")

        # AbuseIPDB (if consent given)
        if not self._consent_chk.isChecked():
            return
        api_key = _load_secret(_KR_ABUSE_API) or self._api_key_field.text().strip()
        if not api_key:
            self._lookup_result.setText(
                self._lookup_result.text()
                + " (AbuseIPDB: no API key configured)"
            )
            return

        if self._abuse_worker and self._abuse_worker.isRunning():
            return

        self._lookup_btn.setEnabled(False)
        self._lookup_btn.setText("Checking…")
        self._abuse_worker = AbuseIpDbWorker(ip=ip, api_key=api_key)
        self._abuse_worker.result_ready.connect(self._on_abuse_result)
        self._abuse_worker.no_result.connect(
            lambda msg: self._on_abuse_no_result(msg, local_hit)
        )
        self._abuse_worker.not_testable.connect(self._on_abuse_not_testable)
        self._abuse_worker.error.connect(self._on_abuse_error)
        self._abuse_worker.start()

    def _on_abuse_result(self, result: AbuseIpDbResult) -> None:
        self._lookup_btn.setEnabled(True)
        self._lookup_btn.setText("Check IP")
        score = result.abuse_score
        color = _s.RED if score >= 25 else (_s.AMBER if score >= 5 else _s.GREEN)
        cats  = ", ".join(result.categories) if result.categories else "none"
        self._lookup_result.setText(
            f"<b style='color:{color}'>AbuseIPDB score: {score}/100</b> — "
            f"{result.isp} ({result.country}) | categories: {cats} | "
            f"reports: {result.total_reports}"
        )
        self._lookup_result.setTextFormat(Qt.TextFormat.RichText)

    def _on_abuse_no_result(self, msg: str, local_hit: Optional[ThreatEntry]) -> None:
        self._lookup_btn.setEnabled(True)
        self._lookup_btn.setText("Check IP")
        base = self._lookup_result.text()
        self._lookup_result.setText(f"{base} | AbuseIPDB: {msg}")

    def _on_abuse_not_testable(self, msg: str) -> None:
        self._lookup_btn.setEnabled(True)
        self._lookup_btn.setText("Check IP")
        base = self._lookup_result.text()
        self._lookup_result.setText(f"{base} | {worker_error_text(WE.ABUSEIPDB_NOT_TESTABLE)}")
        record_worker_error(WE.ABUSEIPDB_NOT_TESTABLE, msg)

    def _on_abuse_error(self, msg: str) -> None:
        self._lookup_btn.setEnabled(True)
        self._lookup_btn.setText("Check IP")
        base = self._lookup_result.text()
        # The label also carries the local-feed verdict, so the message is appended, not replaced.
        self._lookup_result.setText(f"{base} | {worker_error_text(WE.ABUSEIPDB_LOOKUP)}")
        record_worker_error(WE.ABUSEIPDB_LOOKUP, msg)
