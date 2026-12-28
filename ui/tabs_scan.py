"""
tabs_scan.py — _ScanTabsMixin: scan result tab content builders (M1–M5).

Extracted from ui/tabs.py (Sprint 8). Contains the five main scan-result
tab builders plus their event handlers and filter helpers.
"""
from __future__ import annotations

import logging

from PyQt6.QtCore import Qt, QSettings, QTimer, pyqtSlot
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from modules.utils import is_npcap_available
from ui.live_graph import LiveGraphWidget
from ui.nav.labels import NavLabel as L
from ui.npcap_banner import NpcapMissingBanner
from ui.tabs_helpers import _make_card, _page_header, _table
from ui.widgets.empty_state_card import EmptyStateCard
from ui import styles as _s
from ui import worker_error_catalogue as WE
from ui.error_display import show_worker_error

_log = logging.getLogger(__name__)

# Logical index of the Name column (audit D3). It is the last logical column, so
# every cell read by position elsewhere is unchanged, and is moved to the front
# on screen by the header.
_M1_NAME_COL = 9
_M1_VERDICT_COL = 8
# The Devices columns that give way on a small window, first to last: {column: (width, at least)}.
_M1_SHRINKS = {1: (145, 105), _M1_NAME_COL: (170, 120), 3: (180, 110), 5: (155, 125)}


class _ScanTabsMixin:
    """Mixin providing scan result tab builders (M1–M5) for Dashboard/TabBuilderMixin.

    Extracted from ui/tabs.py (Sprint 8).
    """

    def _build_m1_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        # ── KPI summary tiles ─────────────────────────────────────────────────
        lay.addWidget(self._build_kpi_bar())

        self._m1_status = QLabel("Not yet scanned.")
        _s.themed_ss(self._m1_status, "color:{TEXT_SECONDARY};font-size:11px;padding:2px 0;")

        self._m1_group_btn = QPushButton("▼▼  Collapse All")
        self._m1_group_btn.setFixedHeight(22)
        _s.themed_ss(self._m1_group_btn, "QPushButton{{background:{BG_DARK};color:{TEXT_MUTED};border:1px solid {BORDER};"
            "border-radius:3px;padding:0 8px;font-size:10px;}}"
            "QPushButton:hover{{background:{BG_HOVER};color:{TEXT_PRIMARY};}}"
            "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
        self._m1_group_btn.setVisible(False)
        self._m1_group_btn.clicked.connect(self._m1_toggle_all_groups)

        _node_grp_on = QSettings("NetSentinel", "NetSentinel").value(
            "devices/group_by_node", False, type=bool
        )
        self._m1_group_by_node: bool = _node_grp_on

        # Segmented view control — always enabled, no plugin gate
        # Shape-I state templates: re-registered via _s.themed_ss on every state
        # flip (see below and scan_enrichment.py) so they follow both the toggle
        # state AND live theme changes.
        self._m1_seg_active_ss = (
            "QPushButton{{background:{ACCENT_DARK};color:{WHITE};border:none;"
            "border-radius:3px;padding:0 10px;font-size:10px;}}"
            "QPushButton:hover{{background:{ACCENT};}}"
        )
        self._m1_seg_inactive_ss = (
            "QPushButton{{background:transparent;color:{TEXT_MUTED};border:none;"
            "border-radius:3px;padding:0 10px;font-size:10px;}}"
            "QPushButton:hover{{background:{BG_HOVER};color:{TEXT_PRIMARY};}}"
        )
        _seg_frame = QFrame()
        _seg_frame.setFixedHeight(24)
        _s.themed_ss(_seg_frame, "QFrame{{background:{BG_DARK};border:1px solid {BORDER};border-radius:4px;}}")
        _seg_lay = QHBoxLayout(_seg_frame)
        _seg_lay.setContentsMargins(1, 1, 1, 1)
        _seg_lay.setSpacing(0)

        self._m1_seg_list = QPushButton("≡  List")
        self._m1_seg_list.setFixedHeight(22)
        self._m1_seg_list.setCursor(Qt.CursorShape.PointingHandCursor)
        self._m1_seg_list.setToolTip(_s.safe_tooltip("Flat device list"))
        _s.themed_ss(
            self._m1_seg_list,
            self._m1_seg_inactive_ss if _node_grp_on else self._m1_seg_active_ss,
        )
        self._m1_seg_node = QPushButton("⊞  By Node")
        self._m1_seg_node.setFixedHeight(22)
        self._m1_seg_node.setCursor(Qt.CursorShape.PointingHandCursor)
        self._m1_seg_node.setToolTip(_s.safe_tooltip("Group devices by mesh node / AP"))
        _s.themed_ss(
            self._m1_seg_node,
            self._m1_seg_active_ss if _node_grp_on else self._m1_seg_inactive_ss,
        )
        _seg_lay.addWidget(self._m1_seg_list)
        _seg_lay.addWidget(self._m1_seg_node)

        self._m1_seg_list.clicked.connect(lambda: self._on_node_group_toggled(False))
        self._m1_seg_node.clicked.connect(lambda: self._on_node_group_toggled(True))

        _status_row = QHBoxLayout()
        _status_row.setContentsMargins(0, 0, 0, 0)
        _status_row.addWidget(self._m1_status, 1)
        _status_row.addWidget(_seg_frame)
        _status_row.addSpacing(4)
        _status_row.addWidget(self._m1_group_btn)

        # Integration discovery banner — hidden until _check_integration_banner() knows the router
        self._m1_int_banner = QFrame()
        self._m1_int_banner.setVisible(False)
        _ib_lay = QHBoxLayout(self._m1_int_banner)
        _ib_lay.setContentsMargins(10, 5, 10, 5)
        _ib_lay.setSpacing(8)
        _s.themed_ss(
            self._m1_int_banner,
            lambda: f"QFrame {{ background:{_s.alpha(_s.ACCENT, 0x18)};"
                    f" border:1px solid {_s.alpha(_s.ACCENT, 0x55)}; border-radius:4px; }}",
        )
        self._m1_int_lbl = QLabel()
        _s.themed_ss(self._m1_int_lbl, "color:{TEXT_PRIMARY}; font-size:11px; background:transparent; border:none;")
        _ib_lay.addWidget(self._m1_int_lbl, 1)
        _int_cfg_btn = QPushButton("Set it up  →")
        _int_cfg_btn.setFixedHeight(22)
        _int_cfg_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        _s.themed_ss(_int_cfg_btn, "QPushButton {{ background:{ACCENT}; color:{WHITE}; border:none;"
            " border-radius:3px; font-size:10px; padding:0 10px; }}"
            "QPushButton:hover {{ background:{ACCENT_DARK}; }}"
            "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
        _int_cfg_btn.clicked.connect(
            lambda: self._nav_rail_go_to(L.HARDWARE)
        )
        _ib_lay.addWidget(_int_cfg_btn)

        self._m1_node_hint = QLabel()   # hidden stub — hint lives in By Node group header
        self._m1_node_hint.setVisible(False)

        self._m1_table = self._m1_build_table()

        # Shown until the first device is found
        self._m1_empty = EmptyStateCard(
            icon="◆",
            title="No devices found yet",
            what_it_shows="Every device on your network, with its name, address and maker.",
            why_it_matters="You can spot a device that should not be there.",
            btn_label="Scan Network",
        )
        self._m1_empty.clicked.connect(self._start_full_scan)

        # ── Card wrapping table + empty state ─────────────────────────────────
        m1_card, m1_body = _make_card("Discovered Devices")

        # Search bar + filter chips (FILTER-1)
        _frow_w = QWidget()
        _frow_w.setStyleSheet("background:transparent;")
        _frow = QHBoxLayout(_frow_w)
        _frow.setContentsMargins(8, 5, 8, 4)
        _frow.setSpacing(6)

        self._m1_search = QLineEdit()
        self._m1_search.setPlaceholderText("Search IP, hostname, MAC, vendor…")
        self._m1_search.setFixedHeight(26)
        self._m1_search.setClearButtonEnabled(True)
        _s.themed_ss(self._m1_search, "QLineEdit {{ background:{BG_DARK}; color:{TEXT_PRIMARY};"
            " border:1px solid {BORDER}; border-radius:3px; padding:0 6px; font-size:11px; }}"
            "QLineEdit:focus {{ border-color:{ACCENT}; }}")
        self._m1_search.textChanged.connect(self._m1_apply_filter)
        _frow.addWidget(self._m1_search, 1)

        # Shape-I state templates: re-registered via _s.themed_ss on each chip flip.
        self._m1_chip_active_ss = (
            "QPushButton {{ background:{ACCENT}; color:{WHITE}; border:none;"
            " border-radius:3px; padding:0 8px; font-size:10px; }}"
        )
        self._m1_chip_inactive_ss = (
            "QPushButton {{ background:transparent; color:{TEXT_MUTED};"
            " border:1px solid {BORDER}; border-radius:3px; padding:0 8px; font-size:10px; }}"
            "QPushButton:hover {{ color:{TEXT_PRIMARY}; border-color:{TEXT_MUTED}; }}"
        )
        self._m1_chip = "all"
        self._m1_chip_btns: dict = {}
        for _ckey, _clabel in (
            ("all", "All"), ("online", "Online"),
            ("offline", "Offline"), ("unknown", "Unknown vendor"),
        ):
            _cbtn = QPushButton(_clabel)
            _cbtn.setFixedHeight(22)
            _cbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            _s.themed_ss(
                _cbtn,
                self._m1_chip_active_ss if _ckey == "all" else self._m1_chip_inactive_ss,
            )
            _cbtn.clicked.connect(lambda _=False, k=_ckey: self._m1_set_chip(k))
            self._m1_chip_btns[_ckey] = _cbtn
            _frow.addWidget(_cbtn)

        from ui.widgets.density_toggle import DensityToggle
        _frow.addSpacing(4)
        _frow.addWidget(DensityToggle("m1_devices", self._m1_table))

        m1_body.addWidget(_frow_w)

        # Stack: table on top, empty label behind — we toggle visibility
        from PyQt6.QtWidgets import QStackedWidget as _SW
        self._m1_stack = _SW()
        self._m1_stack.addWidget(self._m1_empty)   # index 0 — empty state
        self._m1_stack.addWidget(self._m1_table)   # index 1 — live data
        self._m1_stack.setCurrentIndex(0)
        self._m1_stack.currentChanged.connect(lambda _index: self._m1_fit_timer.start())
        m1_body.addWidget(self._m1_stack)

        lay.addLayout(_status_row)
        lay.addWidget(self._m1_int_banner)
        lay.addWidget(m1_card, 1)

        from ui.widgets.explainer_panel import ExplainerPanel
        self._m1_explainer = ExplainerPanel("rogue_device")
        self._m1_explainer.navigate_to.connect(self._nav_rail_go_to)
        lay.addWidget(self._m1_explainer)
        return w

    def _m1_build_table(self):
        """The Devices table: columns, widths, sorting, menu and double-click."""
        t = _table([
            "IP Address", "Hostname", "MAC Address", "Vendor", "Risk", "Device Type",
            "Node", "Band", "Verdict", "Name",
        ])
        # Addresses are fixed length, so they take what they need; the room goes to the
        # device type and to the verdict, which must not slide off the table's edge.
        for col, (width, _least) in _M1_SHRINKS.items():
            t.setColumnWidth(col, width)
        t.setColumnWidth(0, 105)
        t.setColumnWidth(2, 115)
        t.setColumnWidth(4, 70)
        t.setColumnWidth(6, 155)
        t.setColumnWidth(7, 55)
        # Node (6) and Band (7) are hidden until a Deco scan populates them
        t.setColumnHidden(6, True)
        t.setColumnHidden(7, True)
        # Name (audit D3) is read first, so it is drawn first.
        t.horizontalHeader().moveSection(_M1_NAME_COL, 0)
        _s.themed_ss(t, "QTableWidget::item:hover {{ background-color: {BG_HOVER}; }}")

        # Column sorting (click header to sort ascending/descending). The router comes first
        # until the user picks another order; Qt's own default is the last address first.
        _qs = QSettings("NetSentinel", "NetSentinel")
        t.horizontalHeader().setSortIndicator(
            max(0, _qs.value("home/m1_sort_col", 0, type=int)),
            Qt.SortOrder(_qs.value("home/m1_sort_order", 0, type=int)))
        t.setSortingEnabled(True)
        t.horizontalHeader().setSortIndicatorShown(True)
        t.horizontalHeader().sortIndicatorChanged.connect(
            self._m1_sort_changed
        )

        # Right-click context menu
        t.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        t.customContextMenuRequested.connect(self._m1_context_menu)

        # Double-click → the device's quick profile (audit D1)
        t.doubleClicked.connect(self._m1_row_double_clicked)

        self._m1_fit_timer = QTimer(self)       # a page has its size only once it is on screen
        self._m1_fit_timer.setSingleShot(True)
        self._m1_fit_timer.timeout.connect(self._m1_fit_columns)
        t.horizontalHeader().sectionResized.connect(self._m1_column_resized)
        t.horizontalScrollBar().rangeChanged.connect(lambda *_: self._m1_fit_timer.start())
        return t

    _m1_fitting = False             # the app itself is setting widths
    _m1_widths_by_user = False      # the user has dragged the edge of a column

    def _m1_column_resized(self, col: int, old: int, new: int) -> None:
        if col == _M1_VERDICT_COL:
            self._m1_fit_timer.start()      # it takes what is left: the table changed its width
        elif (old and new and not self._m1_fitting
                and QApplication.mouseButtons() & Qt.MouseButton.LeftButton):
            self._m1_widths_by_user = True

    def _m1_fit_columns(self) -> None:
        """On a small window the names and makers get narrower (the mouse shows the whole text), so
        that the verdict stays in view. Each time the table gets another width: its scroll bar
        appears, the menu slides in, the window changes. Never again once the user set a width."""
        t = self._m1_table
        if self._m1_widths_by_user or not t.isVisible():
            return
        shown = [c for c in range(t.columnCount()) if c != _M1_VERDICT_COL and not t.isColumnHidden(c)]
        wanted = 110 + sum(_M1_SHRINKS[c][0] if c in _M1_SHRINKS else t.columnWidth(c) for c in shown)
        short = max(0, wanted - t.viewport().width())
        self._m1_fitting = True
        for col, (width, least) in _M1_SHRINKS.items():
            cut = min(short, width - least)
            short -= cut
            if t.columnWidth(col) != width - cut:
                t.setColumnWidth(col, width - cut)
        self._m1_fitting = False

    @pyqtSlot('QModelIndex')
    def _m1_row_double_clicked(self, index) -> None:
        """Double-click a device row → open its quick profile (audit D1).

        Looked up by the row's MAC: one address is routinely held by several
        devices (RULE-ID1), so the address is used only when the row has no MAC.
        Port Scan stays on the row menu.
        """
        row = index.row()
        first = self._m1_table.item(row, 0)
        if first is None or first.data(Qt.ItemDataRole.UserRole) == "__sat_header__":
            return
        mac = (self._m1_table.item(row, 2) or QTableWidgetItem()).text().strip().lower()
        if mac in ("", "?", "—", "00:00:00:00:00:00"):
            mac = ""
        key = mac or first.text().strip()
        popover = getattr(self, "_device_popover", None)
        if key and popover is not None:
            rect = self._m1_table.visualRect(index)
            popover.show_for(key, self._m1_table.viewport().mapToGlobal(rect.bottomLeft()))

    def _m1_set_chip(self, key: str) -> None:
        self._m1_chip = key
        for k, btn in self._m1_chip_btns.items():
            _s.themed_ss(
                btn,
                self._m1_chip_active_ss if k == key else self._m1_chip_inactive_ss,
            )
        self._m1_apply_filter()

    def _m1_apply_filter(self) -> None:
        text = self._m1_search.text().lower().strip()
        chip = self._m1_chip
        for row in range(self._m1_table.rowCount()):
            text_match = not text or any(
                text in (self._m1_table.item(row, col) or QTableWidgetItem()).text().lower()
                for col in (_M1_NAME_COL, 0, 1, 2, 3)
            )
            risk_item = self._m1_table.item(row, 4)
            risk = (risk_item.text() if risk_item else "").upper()
            vendor_item = self._m1_table.item(row, 3)
            vendor = (vendor_item.text() if vendor_item else "").lower().strip()
            if chip == "all":
                chip_match = True
            elif chip == "online":
                chip_match = risk != "UNKNOWN"
            elif chip == "offline":
                chip_match = risk == "UNKNOWN"
            else:
                chip_match = vendor in ("unknown", "—", "")
            self._m1_table.setRowHidden(row, not (text_match and chip_match))

    def _m1_refresh_names(self) -> None:
        """Fill the Name column and show the user's type corrections (audit D3).

        The name is the one alerts use (custom name > hostname > type > vendor,
        RULE-ALERT3) and the brightest word in its row: it is what people look
        for. A type or a maker that stands in for a missing name is grey. A type
        the user set replaces the detected type in Device Type. Runs after every
        rebuild of the table and after a rename.
        """
        t = self._m1_table
        store = getattr(self, "_store", None)
        if store is None or t.columnCount() <= _M1_NAME_COL:
            return
        try:
            names = store.get_device_names()
            types = store.get_all_classification_overrides()
        except Exception:
            # The column keeps what it showed; the next scan or rename retries.
            _log.debug("device names could not be read", exc_info=True)
            return
        sorting = t.isSortingEnabled()
        t.setSortingEnabled(False)   # a sorted table moves rows as cells change
        for row in range(t.rowCount()):
            first = t.item(row, 0)
            if first is None or first.data(Qt.ItemDataRole.UserRole) == "__sat_header__":
                continue
            mac = (t.item(row, 2) or QTableWidgetItem()).text().strip().lower()
            if mac in types:
                type_item = t.item(row, 5)
                if type_item is None:
                    type_item = QTableWidgetItem()
                    t.setItem(row, 5, type_item)
                type_item.setText(types[mac])
                type_item.setToolTip(_s.safe_tooltip("The type you set for this device"))
            name, given = names.get(mac, ("", False))
            stands_in = not given and name in {
                (t.item(row, col) or QTableWidgetItem()).text() for col in (3, 5)}
            item = QTableWidgetItem(name or "—")
            item.setForeground(QColor(
                _s.TEXT_MUTED if not name else _s.TEXT_SECONDARY if stands_in else _s.TEXT_PRIMARY
            ))
            if name and not stands_in:
                font = item.font()
                font.setWeight(QFont.Weight.DemiBold)
                item.setFont(font)
            if given:
                item.setToolTip(_s.safe_tooltip("The name you gave this device"))
            t.setItem(row, _M1_NAME_COL, item)
        t.setSortingEnabled(sorting)
        self._count_unidentified()

    def _m1_sort_changed(self, col: int, order) -> None:
        qs = QSettings("NetSentinel", "NetSentinel")
        qs.setValue("home/m1_sort_col", col)
        qs.setValue("home/m1_sort_order", order.value)

    def _m1_context_menu(self, pos):
        from PyQt6.QtWidgets import QMenu
        row = self._m1_table.rowAtIndex(pos) if hasattr(self._m1_table, 'rowAtIndex') \
              else self._m1_table.rowAt(pos.y())
        if row < 0:
            return
        first = self._m1_table.item(row, 0)
        if first and first.data(Qt.ItemDataRole.UserRole) == "__sat_header__":
            return
        ip  = (first or QTableWidgetItem()).text()
        mac = (self._m1_table.item(row, 2) or QTableWidgetItem()).text()
        menu = QMenu(self)
        _s.themed_ss(menu, "background:{BG_CARD}; color:{TEXT_PRIMARY}; border:1px solid {BORDER};")
        # Alert model v3 (RULE-ALERT3): device alerts are opt-in per device, so
        # the switch belongs on the device row. known_device keys are lowercase;
        # a row the store does not know yet cannot be marked, renamed or retyped
        # (the UPDATE would silently match nothing), so those items are shown
        # disabled until a scan stores it.
        _mac_key = (mac or "").strip().lower()
        _known = None
        try:
            if self._store and _mac_key:
                _known = self._store.get_known_devices().get(_mac_key)
        except Exception:
            # Shown disabled rather than offering a switch that cannot be saved.
            _log.debug("known-device lookup failed for %s", _mac_key, exc_info=True)
            _known = None
        # Audit D3: naming and correcting a device happen where it is listed.
        _type_cell = (self._m1_table.item(row, 5) or QTableWidgetItem()).text().strip()
        act_rename = menu.addAction("✏  Rename…")
        act_retype = menu.addAction(
            f"🏷  Change type…  ({_type_cell})" if _type_cell else "🏷  Change type…"
        )
        act_rename.setEnabled(_known is not None)
        act_retype.setEnabled(_known is not None)
        menu.addSeparator()
        act_scan     = menu.addAction(f"🔍  Port Scan  {ip}")
        # Audit D2: geolocation and AbuseIPDB only know public internet
        # addresses — the same test the AbuseIPDB lookup itself applies.
        from modules.threat_intel import _is_public_ip
        _public = _is_public_ip(ip.strip())
        act_geo       = menu.addAction("🗺  Show on Geolocation Map →") if _public else None
        act_abuseipdb = menu.addAction("🛡  Check IP (AbuseIPDB) →") if _public else None
        act_wol      = menu.addAction(f"⚡  Wake-on-LAN  →  {mac}")
        # Show CVE Tracker link only when this IP has tracked CVE entries
        _has_cves = False
        try:
            if self._store:
                _has_cves = any(c.get("host") == ip for c in self._store.list_cve_lifecycles())
        except Exception:
            pass  # non-fatal
        act_cve = menu.addAction(f"🔎  View in CVE Tracker →") if _has_cves else None
        menu.addSeparator()
        act_watch = menu.addAction(
            "🔔  Stop alerting on this device" if _known and _known.alert_opt_in
            else "🔔  Alert me if this device goes down"
        )
        act_watch.setEnabled(_known is not None)
        menu.addSeparator()
        act_fix      = menu.addAction("🔧  How to Fix")
        menu.addSeparator()
        act_copy_ip  = menu.addAction("📋  Copy IP")
        act_copy_mac = menu.addAction("📋  Copy MAC")
        act_copy_row = menu.addAction("📋  Copy full row")
        chosen = menu.exec(self._m1_table.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen == act_rename and _known is not None:
            from ui.dialog_utils import run_dialog
            from ui.widgets.inventory_dialogs import _DeviceLabelDialog
            if run_dialog(_DeviceLabelDialog(_mac_key, self._store, self)):
                self._m1_refresh_names()
        elif chosen == act_retype and _known is not None:
            from ui.dialog_utils import run_dialog
            from ui.widgets.inventory_dialogs import _TypeOverrideDialog
            try:
                _override = self._store.get_classification_override(_mac_key)
            except Exception:
                _log.debug("type override lookup failed for %s", _mac_key, exc_info=True)
                _override = None
            # The type on the row, which the menu item also names.
            _detected = _type_cell or _known.device_type or "Unknown Device"
            if run_dialog(_TypeOverrideDialog(_mac_key, _detected, _override,
                                              self._store, self)):
                self._m1_refresh_names()
        elif chosen == act_scan:
            self._run_port_scan(ip)
        elif act_geo is not None and chosen == act_geo:
            self._show_ip_on_geo_map(ip)
        elif act_abuseipdb is not None and chosen == act_abuseipdb:
            self._threat_intel_page.check_ip(ip)
            self._nav_rail_go_to(L.THREAT_INTEL)
        elif act_cve and chosen == act_cve:
            self._nav_rail_go_to(L.CVE_TRACKER)
        elif chosen == act_wol:
            self._send_wol(mac)
        elif chosen == act_watch and _known is not None:
            from modules.device_admin import set_device_alert_opt_in
            from ui.error_display import edit_not_saved
            try:
                # The row's IP fills a known_device row that has none: the
                # monitor looks watched devices up by IP (RULE-ALERT3).
                set_device_alert_opt_in(self._store, _mac_key, not _known.alert_opt_in,
                                        ip=ip.strip() or None)
            except Exception as exc:
                edit_not_saved("that alert setting", exc)
        elif chosen == act_fix:
            rem = ""
            if self._m1_result:
                for d in self._m1_result.get("devices", []):
                    d_ip = d.get("ip", "") if isinstance(d, dict) else getattr(d, "ip", "")
                    if d_ip == ip:
                        rem = d.get("remediation", "") if isinstance(d, dict) else getattr(d, "remediation", "")
                        break
            self._show_how_to_fix(ip, rem or "No specific remediation available for this device.")
        elif chosen == act_copy_ip:
            from PyQt6.QtWidgets import QApplication
            QApplication.clipboard().setText(ip)
        elif chosen == act_copy_mac:
            from PyQt6.QtWidgets import QApplication
            QApplication.clipboard().setText(mac)
        elif chosen == act_copy_row:
            from PyQt6.QtWidgets import QApplication
            parts = []
            for col in range(self._m1_table.columnCount()):
                item = self._m1_table.item(row, col)
                parts.append(item.text() if item else "")
            QApplication.clipboard().setText("\t".join(parts))

    # ── Module 2 ──────────────────────────────────────────────────────────────

    def _build_m2_tab(self) -> QWidget:
        from PyQt6.QtWidgets import QStackedWidget

        # ── Page 0: empty state ───────────────────────────────────────────────
        empty = QWidget()
        evl = QVBoxLayout(empty)
        evl.addWidget(NpcapMissingBanner(parent=empty))
        evl.addStretch()
        em_desc = QLabel(
            "STP/BPDU frame capture identifies unauthorised Spanning Tree root bridges\n"
            "that cause intermittent network drops and DNS failures."
        )
        em_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        em_desc.setWordWrap(True)
        _s.themed_ss(em_desc, "color:{TEXT_SECONDARY}; font-size:12px;")
        em_btn = QPushButton("Start STP Capture")
        em_btn.setObjectName("btnScan")
        em_btn.setFixedWidth(200)
        em_btn.clicked.connect(self._start_full_scan)
        evl.addWidget(em_desc)  # no alignment=: it would clip the wrapped text (RULE-UI2)
        evl.addSpacing(12)
        evl.addWidget(em_btn, alignment=Qt.AlignmentFlag.AlignCenter)
        evl.addStretch()
        em_btn.setVisible(is_npcap_available())

        # ── Page 1: content ───────────────────────────────────────────────────
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(NpcapMissingBanner(parent=content))
        lay.addWidget(_page_header(
            "Rogue Bridge Detection",
            "Identifies devices claiming to be network switches via Spanning Tree Protocol"
            " — a sign of misconfiguration or an unauthorized device."
        ))
        self._m2_status = QLabel("Not yet scanned.")
        _s.themed_ss(self._m2_status, "color:{TEXT_SECONDARY};font-size:11px;padding:2px 0;")
        lay.addWidget(self._m2_status)
        card, card_body = _make_card("STP Frames Detected")
        self._m2_table = _table([
            "Source MAC", "BPDU Type", "Root MAC", "Bridge Priority",
            "Hello (s)", "MaxAge (s)", "FwdDelay (s)", "Rogue?"
        ])
        self._m2_table.setColumnWidth(0, 150)
        self._m2_table.setColumnWidth(1, 80)
        self._m2_table.setColumnWidth(2, 150)
        self._m2_table.setColumnWidth(3, 120)   # "Bridge Priority"
        self._m2_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._m2_table.customContextMenuRequested.connect(self._m2_context_menu)
        card_body.addWidget(self._m2_table)
        lay.addWidget(card, 1)
        from ui.widgets.explainer_panel import ExplainerPanel
        self._m2_explainer = ExplainerPanel("stp_rogue")
        self._m2_explainer.navigate_to.connect(self._nav_rail_go_to)
        lay.addWidget(self._m2_explainer)

        self._m2_stack = QStackedWidget()
        self._m2_stack.addWidget(empty)
        self._m2_stack.addWidget(content)
        return self._m2_stack

    def _m2_context_menu(self, pos):
        from PyQt6.QtWidgets import QMenu
        row = self._m2_table.rowAt(pos.y())
        if row < 0:
            return
        src_mac = (self._m2_table.item(row, 0) or QTableWidgetItem()).text()
        # The cell reads "⚠ YES": compared with "YES" it never matched, so a rogue bridge
        # got the "not currently rated as rogue" advice.
        is_rogue = "YES" in (self._m2_table.item(row, 7) or QTableWidgetItem()).text().upper()
        menu = QMenu(self)
        _s.themed_ss(menu, "background:{BG_CARD}; color:{TEXT_PRIMARY}; border:1px solid {BORDER};")
        act_fix  = menu.addAction("🔧  How to Fix")
        menu.addSeparator()
        act_copy = menu.addAction("📋  Copy MAC")
        chosen = menu.exec(self._m2_table.viewport().mapToGlobal(pos))
        if chosen == act_fix:
            if is_rogue:
                rem = (
                    f"A rogue STP Root Bridge was detected from {src_mac}. "
                    "Disconnect the Ethernet cable from this device immediately. "
                    "If it is a mesh satellite (e.g. Google Nest, TP-Link Deco), it must use "
                    "Wi-Fi backhaul only — do not connect it via Ethernet. "
                    "After disconnecting, wait 60 seconds for the real router to reclaim the Root Bridge role, "
                    "then re-run this scan to confirm the network is stable."
                )
            else:
                rem = (
                    f"Device {src_mac} is sending STP BPDUs but is not currently rated as rogue. "
                    "This is expected for your main router or managed switch. "
                    "If you see repeated outages, verify this MAC belongs to your router."
                )
            self._show_how_to_fix(src_mac, rem)
        elif chosen == act_copy:
            from PyQt6.QtWidgets import QApplication
            QApplication.clipboard().setText(src_mac)

    # ── Module 3 ──────────────────────────────────────────────────────────────

    def _build_m3_tab(self) -> QWidget:
        from PyQt6.QtWidgets import QStackedWidget

        # ── Page 0: empty state ───────────────────────────────────────────────
        empty = QWidget()
        evl = QVBoxLayout(empty)
        evl.addWidget(NpcapMissingBanner(parent=empty))
        evl.addStretch()
        em_desc = QLabel(
            "Live packet capture measures broadcast and multicast rates\n"
            "and identifies the device causing a broadcast storm."
        )
        em_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        em_desc.setWordWrap(True)
        _s.themed_ss(em_desc, "color:{TEXT_SECONDARY}; font-size:12px;")
        em_btn = QPushButton("Start Broadcast Capture")
        em_btn.setObjectName("btnScan")
        em_btn.setFixedWidth(220)
        em_btn.clicked.connect(self._start_full_scan)
        evl.addWidget(em_desc)  # no alignment=: it would clip the wrapped text (RULE-UI2)
        evl.addSpacing(12)
        evl.addWidget(em_btn, alignment=Qt.AlignmentFlag.AlignCenter)
        evl.addStretch()
        em_btn.setVisible(is_npcap_available())

        # ── Page 1: content ───────────────────────────────────────────────────
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(NpcapMissingBanner(parent=content))
        lay.addWidget(_page_header(
            "Broadcast Storm Analysis",
            "Detects packet floods that can slow or crash your network"
            " — usually a faulty switch or routing loop."
        ))
        self._m3_status = QLabel("Not yet scanned.")
        _s.themed_ss(self._m3_status, "color:{TEXT_SECONDARY};font-size:11px;padding:2px 0;")
        lay.addWidget(self._m3_status)
        stats = QHBoxLayout()
        self._m3_bcast_lbl = self._stat_label("Broadcast/s", "—")
        self._m3_mcast_lbl = self._stat_label("Multicast/s", "—")
        self._m3_ratio_lbl = self._stat_label("Bcast ratio", "—")
        self._m3_level_lbl = self._stat_label("Storm level", "—")
        for w2 in (self._m3_bcast_lbl, self._m3_mcast_lbl,
                   self._m3_ratio_lbl, self._m3_level_lbl):
            stats.addWidget(w2)
        stats.addStretch()
        lay.addLayout(stats)
        card, card_body = _make_card("Broadcast Sources")
        self._m3_table = _table(["Source MAC", "Broadcast Packets", "Rogue Match?"])
        self._m3_table.setColumnWidth(0, 160)
        self._m3_table.setColumnWidth(1, 160)
        self._m3_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._m3_table.customContextMenuRequested.connect(self._m3_context_menu)
        card_body.addWidget(self._m3_table)
        lay.addWidget(card, 1)
        from ui.widgets.explainer_panel import ExplainerPanel
        self._m3_explainer = ExplainerPanel("broadcast_storm")
        self._m3_explainer.navigate_to.connect(self._nav_rail_go_to)
        lay.addWidget(self._m3_explainer)

        self._m3_stack = QStackedWidget()
        self._m3_stack.addWidget(empty)
        self._m3_stack.addWidget(content)
        return self._m3_stack

    def _m3_context_menu(self, pos):
        from PyQt6.QtWidgets import QMenu
        row = self._m3_table.rowAt(pos.y())
        if row < 0:
            return
        src_mac = (self._m3_table.item(row, 0) or QTableWidgetItem()).text()
        bcast   = (self._m3_table.item(row, 1) or QTableWidgetItem()).text()
        menu = QMenu(self)
        _s.themed_ss(menu, "background:{BG_CARD}; color:{TEXT_PRIMARY}; border:1px solid {BORDER};")
        act_fix  = menu.addAction("🔧  How to Fix")
        act_copy = menu.addAction("📋  Copy MAC")
        chosen = menu.exec(self._m3_table.viewport().mapToGlobal(pos))
        if chosen == act_fix:
            rem = (
                f"Device {src_mac} sent {bcast} broadcast packets. "
                "To resolve a broadcast storm: "
                "1. Identify the physical device using the MAC address "
                "(check your router's DHCP table). "
                "2. Restart or reboot that device. "
                "3. Check for firmware updates — faulty firmware is a common cause. "
                "4. If the storm continues, disconnect the device from the network "
                "and move it to a separate VLAN or guest network. "
                "5. High broadcast rates from IoT devices (cameras, smart plugs) often indicate "
                "a failing device that needs replacement."
            )
            self._show_how_to_fix(src_mac, rem)
        elif chosen == act_copy:
            from PyQt6.QtWidgets import QApplication
            QApplication.clipboard().setText(src_mac)

    # ── Module 4 ──────────────────────────────────────────────────────────────

    def _build_m4_tab(self) -> QWidget:
        from PyQt6.QtWidgets import QStackedWidget

        # ── Page 0: empty state ───────────────────────────────────────────────
        empty = QWidget()
        evl = QVBoxLayout(empty)
        evl.addStretch()
        em_desc = QLabel(
            "No WiFi scan has been run yet.\n"
            "The scan lists the networks around you and shows when a neighbour's\n"
            "network disturbs yours."
        )
        em_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        em_desc.setWordWrap(True)
        _s.themed_ss(em_desc, "color:{TEXT_SECONDARY}; font-size:12px;")
        em_btn = QPushButton("Scan for WiFi Networks")
        em_btn.setObjectName("btnScan")
        em_btn.setFixedWidth(220)
        em_btn.clicked.connect(self._start_full_scan)
        evl.addWidget(em_desc)  # no alignment=: it would clip the wrapped text (RULE-UI2)
        evl.addSpacing(12)
        evl.addWidget(em_btn, alignment=Qt.AlignmentFlag.AlignCenter)
        evl.addStretch()

        # ── Page 1: content ───────────────────────────────────────────────────
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(_page_header(
            "WiFi Networks",
            "Wireless scan — SSID enumeration, rogue AP detection, co-channel interference"
        ))
        self._m4_status = QLabel("Not yet scanned.")
        self._m4_status.setWordWrap(True)   # why a scan could not run takes two lines
        _s.themed_ss(self._m4_status, "color:{TEXT_SECONDARY};font-size:11px;padding:2px 0;")
        lay.addWidget(self._m4_status)

        # Deco band-usage KPI chips — hidden until mesh data arrives
        self._m4_deco_bar = self._build_m4_deco_bar()
        self._m4_deco_bar.setVisible(False)
        lay.addWidget(self._m4_deco_bar)

        card, card_body = _make_card("Detected Networks")
        self._m4_table = _table([
            "SSID", "BSSID", "Nodes", "Channel", "Band", "Signal (dBm)",
            "Setup SSID?", "Co-Channel?", "WPS?", "Connected?",
        ])
        self._m4_table.setColumnWidth(0, 180)
        self._m4_table.setColumnWidth(1, 150)
        self._m4_table.setColumnWidth(2, 55)   # Nodes
        self._m4_table.setColumnWidth(5, 105)  # Signal range
        self._m4_table.setColumnWidth(8, 60)   # WPS
        self._m4_table.setColumnWidth(9, 95)   # Connected
        card_body.addWidget(self._m4_table)
        lay.addWidget(card, 1)

        self._m4_stack = QStackedWidget()
        self._m4_stack.addWidget(empty)
        self._m4_stack.addWidget(content)
        return self._m4_stack

    def _build_m4_deco_bar(self) -> QWidget:
        """KPI chips showing Deco band usage — revealed when mesh data is present."""
        bar = QWidget()
        bar.setFixedHeight(62)
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 2, 0, 4)
        row.setSpacing(8)

        def _chip(dot_token: str, label: str):
            tile = QFrame()
            tile.setObjectName("card")
            _s.themed_ss(
                tile,
                lambda tk=dot_token: f"QFrame#card{{background:{_s.BG_CARD};border:1px solid {_s.BORDER};"
                                     f"border-left:3px solid {getattr(_s, tk)};border-radius:0px;}}",
            )
            vl = QVBoxLayout(tile)
            vl.setContentsMargins(8, 4, 8, 4)
            vl.setSpacing(1)
            hdr = QHBoxLayout()
            hdr.setSpacing(4)
            dot = QLabel("●")
            _s.themed_ss(
                dot,
                lambda tk=dot_token: f"color:{getattr(_s, tk)};font-size:9px;background:transparent;border:none;",
            )
            lbl = QLabel(label.upper())
            _s.themed_ss(lbl, "color:{TEXT_MUTED};font-size:9px;font-weight:bold;"
                "letter-spacing:0.5px;background:transparent;border:none;")
            hdr.addWidget(dot); hdr.addWidget(lbl); hdr.addStretch()
            vl.addLayout(hdr)
            val = QLabel("—")
            _s.themed_ss(val, "color:{TEXT_MUTED};font-size:18px;font-weight:bold;"
                              "background:transparent;border:none;")
            vl.addWidget(val)
            return tile, val

        header = QLabel("Deco band usage")
        _s.themed_ss(header, "color:{TEXT_MUTED};font-size:10px;padding:0;background:transparent;")
        row.addWidget(header)

        t1, self._m4_chip_24   = _chip("GREEN",          "2.4 GHz clients")
        t2, self._m4_chip_5    = _chip("ACCENT",         "5 GHz clients")
        t3, self._m4_chip_6    = _chip("CHART_PURPLE",   "6 GHz clients")
        t4, self._m4_chip_wired = _chip("TEXT_SECONDARY", "Wired clients")
        for t in (t1, t2, t3, t4):
            row.addWidget(t, 1)
        row.addStretch()
        return bar

    def _update_m4_deco_chips(self) -> None:
        """Refresh Deco band-usage chips from current mesh enrichment data."""
        if not getattr(self, "_mesh_enrichment", None):
            return
        counts: dict = {"2.4G": 0, "5G": 0, "6G": 0, "Wired": 0}
        for mc in self._mesh_enrichment.values():
            band = getattr(mc, "band", "")
            if band in counts:
                counts[band] += 1
        self._m4_chip_24.setText(str(counts["2.4G"]))
        self._m4_chip_5.setText(str(counts["5G"]))
        self._m4_chip_6.setText(str(counts["6G"]))
        self._m4_chip_wired.setText(str(counts["Wired"]))
        self._m4_deco_bar.setVisible(True)

    # ── Module 5 ──────────────────────────────────────────────────────────────

    def _build_m5_tab(self) -> QWidget:
        from PyQt6.QtWidgets import QStackedWidget

        # ── Page 0: empty state ───────────────────────────────────────────────
        empty = QWidget()
        evl = QVBoxLayout(empty)
        evl.addStretch()
        em_desc = QLabel(
            "Continuous RTT and DNS monitoring hasn't started yet.\n"
            "Run a scan to begin measuring latency and detecting outages."
        )
        em_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        em_desc.setWordWrap(True)
        _s.themed_ss(em_desc, "color:{TEXT_SECONDARY}; font-size:12px;")
        em_btn = QPushButton("Start Monitoring")
        em_btn.setObjectName("btnScan")
        em_btn.setFixedWidth(180)
        em_btn.clicked.connect(self._start_full_scan)
        evl.addWidget(em_desc)  # no alignment=: it would clip the wrapped text (RULE-UI2)
        evl.addSpacing(12)
        evl.addWidget(em_btn, alignment=Qt.AlignmentFlag.AlignCenter)
        evl.addStretch()

        # ── Page 1: content ───────────────────────────────────────────────────
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(_page_header(
            "DNS & Outage Monitor",
            "Continuous RTT/DNS monitoring — latency graph, outage detection, STP correlation"
        ))

        from PyQt6.QtWidgets import QTabWidget
        m5_tabs = QTabWidget()
        _s.themed_ss(m5_tabs, "QTabWidget::pane {{ background:{BG_CARD}; border:1px solid {BORDER}; }}"
            "QTabBar::tab {{ background:{BG_CARD}; color:{TEXT_SECONDARY};"
            " padding:4px 14px; border:1px solid {BORDER}; border-bottom:none;"
            " font-size:10px; }}"
            "QTabBar::tab:selected {{ color:{TEXT_PRIMARY}; font-weight:600;"
            " border-top:2px solid {ACCENT}; }}")
        m5_tabs.addTab(self._build_m5_live_monitor_tab(), "Live Monitor")
        m5_tabs.addTab(self._build_m5_dns_benchmark_tab(), "DNS Benchmark")
        lay.addWidget(m5_tabs, 1)

        self._m5_stack = QStackedWidget()
        self._m5_stack.addWidget(empty)
        self._m5_stack.addWidget(content)
        return self._m5_stack

    def _build_m5_live_monitor_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 6, 0, 0)
        lay.setSpacing(6)
        self._m5_status = QLabel("Not yet scanned.")
        self._m5_status.setWordWrap(True)
        _s.themed_ss(self._m5_status, "color:{TEXT_SECONDARY};font-size:11px;padding:2px 0;")
        lay.addWidget(self._m5_status)
        self._graph = LiveGraphWidget()
        self._graph.setMinimumHeight(80)
        lay.addWidget(self._graph, 2)
        card, card_body = _make_card("Detected Outages")
        self._m5_outage_table = _table([
            "Target", "Duration (s)", "Consecutive Drops", "STP Signature?", "Severity"
        ])
        self._m5_outage_table.setColumnWidth(2, 140)
        self._m5_outage_table.setColumnWidth(3, 115)
        card_body.addWidget(self._m5_outage_table)
        lay.addWidget(card, 1)
        from ui.widgets.explainer_panel import ExplainerPanel
        self._m5_explainer = ExplainerPanel("dns_stability")
        self._m5_explainer.navigate_to.connect(self._nav_rail_go_to)
        lay.addWidget(self._m5_explainer)
        return w

    # ── F-23: DNS Benchmark tab ────────────────────────────────────────────────

    def _build_m5_dns_benchmark_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 6, 0, 0)
        lay.setSpacing(6)

        desc = QLabel(
            "Compares your system DNS resolver's latency with the configured public resolvers."
        )
        desc.setWordWrap(True)
        _s.themed_ss(desc, "color:{TEXT_SECONDARY};font-size:11px;padding:2px 0;")
        lay.addWidget(desc)

        ctrl = QHBoxLayout()
        self._dns_bench_btn = QPushButton("Run DNS Benchmark")
        self._dns_bench_btn.setObjectName("btnScan")
        self._dns_bench_btn.clicked.connect(self._start_dns_benchmark)
        self._dns_bench_status = QLabel("Not yet run.")
        _s.themed_ss(self._dns_bench_status, "color:{TEXT_SECONDARY};font-size:11px;padding:0 8px;")
        ctrl.addWidget(self._dns_bench_btn)
        ctrl.addWidget(self._dns_bench_status, 1)
        lay.addLayout(ctrl)

        card, card_body = _make_card("Resolver Latency")
        self._dns_bench_table = _table(["Resolver", "Latency", "Resolved IP", "Status"])
        card_body.addWidget(self._dns_bench_table)
        lay.addWidget(card, 1)
        return w

    def _start_dns_benchmark(self) -> None:
        from workers.dns_benchmark_worker import DnsBenchmarkWorker
        if getattr(self, "_dns_bench_worker", None) and self._dns_bench_worker.isRunning():
            return
        self._dns_bench_btn.setEnabled(False)
        self._dns_bench_status.setText("Running…")
        self._dns_bench_worker = DnsBenchmarkWorker()
        self._dns_bench_worker.result.connect(self._on_dns_benchmark_result)
        self._dns_bench_worker.error.connect(self._on_dns_benchmark_error)
        self._dns_bench_worker.start()

    def _on_dns_benchmark_result(self, results: list) -> None:
        self._dns_bench_table.setRowCount(0)
        for r in results:
            row = self._dns_bench_table.rowCount()
            self._dns_bench_table.insertRow(row)
            lat_str = f"{r.latency_ms:.0f} ms" if r.latency_ms >= 0 else "failed"
            color = _s.GREEN if r.status == "OK" else (_s.AMBER if r.status == "SLOW" else _s.RED)
            for col, val in enumerate([r.server, lat_str, r.resolved_ip or "—", r.status]):
                item = QTableWidgetItem(str(val))
                item.setForeground(QColor(color if col == 3 else _s.TEXT_PRIMARY))
                self._dns_bench_table.setItem(row, col, item)
        self._dns_bench_status.setText("Done.")
        self._dns_bench_btn.setEnabled(True)

    def _on_dns_benchmark_error(self, msg: str) -> None:
        show_worker_error(self._dns_bench_status, msg, WE.DNS_BENCHMARK)
        self._dns_bench_btn.setEnabled(True)
