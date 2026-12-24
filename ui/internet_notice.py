"""
internet_notice.py — _InternetNoticeMixin: the window's one answer to "does the internet work?".

Asks every 30 seconds in the background (at once when no ping gets an answer), and tells the
status bar, the verdict, Home and the banner together. The rules are in modules/internet_state.py.
The one-minute connection test of every scan (DNS & Stability) shows its result from here too.
"""
from __future__ import annotations

import time
from types import SimpleNamespace

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton

from modules.internet_state import ASK_AGAIN_S
from ui import styles as _s
from ui.nav.labels import NavLabel as L
from ui.tabs_helpers import _add_row


class _LanProbe(QThread):
    """Does this PC reach the internet? One answer for each start()."""

    result = pyqtSignal(object)   # internet_state.InternetCheck

    def run(self) -> None:
        from modules.internet_state import check_internet
        self.result.emit(check_internet())


class _InternetNoticeMixin:
    """Dashboard methods. State (set in Dashboard.__init__): ``_internet``,
    ``_lan_check_worker``, ``_lan_check_timer``, ``_lan_banner_dismissed``, ``_outage_since``."""

    def _check_lan_connectivity(self) -> None:
        """HEALTH-2: ask in the background; the answer comes to _on_lan_probe."""
        if self._lan_check_worker is None:      # one for good: a new one every 30 s piled up
            self._lan_check_worker = _LanProbe(self)
            self._lan_check_worker.result.connect(self._on_lan_probe)
        if not self._lan_check_worker.isRunning():
            self._lan_check_worker.start()

    def _on_lan_probe(self, check) -> None:
        was = self._internet.now
        self._internet.on_check(check)
        # A hiccup or an outage? Do not wait 30 s to find out.
        self._lan_check_timer.start(1000 * (ASK_AGAIN_S if self._internet.in_doubt else 30))
        if self._internet.now != was:
            self._internet_changed()

    def _note_ping(self, host: str, status: str) -> None:
        """The Network Logger pinged one test address."""
        was = self._internet.now
        if self._internet.on_ping(host, status):
            self._check_lan_connectivity()      # nothing answers: find out now
        if self._internet.now != was:
            self._internet_changed()

    def _internet_changed(self) -> None:
        """The internet stopped answering or answers again: say so everywhere at once."""
        down = self._internet.now == "down"
        if down:
            self._outage_since = time.strftime("%H:%M")
        else:
            self._lan_banner_dismissed = False      # "Dismiss" lasts for one outage
        if hasattr(self, "_home_page"):
            self._home_page.on_internet(down)
            if self._outage_since and not down:
                self._pending_live_scenario = SimpleNamespace(id="live_connectivity_fail")
                self._home_page.show_past_outage(self._outage_since, time.strftime("%H:%M"))
        if not down:
            self._outage_since = ""
        self._refresh_pulse_bar()

    # ── The connection test of a scan ─────────────────────────────────────────

    def _on_m5_result(self, corr) -> None:
        """``corr`` is a dns_correlator.CorrelatorResult; its own sentence says what happened."""
        self._m5_result = corr
        self._graph_timer.stop()
        self._graph.redraw()
        self._m5_outage_table.setRowCount(0)
        for o in corr.micro_outages:
            _add_row(self._m5_outage_table, [
                o["target"], f"{o['duration']:.1f}", str(o["consecutive_drops"]),
                "Possible" if o in corr.stp_signatures else "No", "MEDIUM",
            ], "MEDIUM")
        icon, colour = ((_s.STATUS_ICON_CRIT, "RED") if corr.no_internet
                        else (_s.STATUS_ICON_WARN, "AMBER")
                        if corr.micro_outages or corr.dns_only_failures
                        else (_s.STATUS_ICON_OK, "TEXT_SECONDARY"))
        self._m5_status.setText(f"{icon}  {corr.plain_verdict}")
        _s.themed_ss(self._m5_status, "color:{" + colour + "};font-size:11px;padding:2px 0;")
        self._update_overall_verdict()

    # ── The banner ────────────────────────────────────────────────────────────

    def _build_lan_banner(self) -> QFrame:
        self._lan_banner = QFrame()
        _s.themed_ss(self._lan_banner, "QFrame {{ background:{AMBER_BG}; border:1px solid {AMBER};"
            " border-radius:4px; }}")
        self._lan_banner.setFixedHeight(32)
        self._lan_banner.setVisible(False)
        row = QHBoxLayout(self._lan_banner)
        row.setContentsMargins(10, 0, 10, 0)
        row.setSpacing(8)
        icon = QLabel("⚠")
        _s.themed_ss(icon, "font-size:13px; color:{AMBER}; border:none; background:transparent;")
        self._lan_banner_lbl = QLabel("")
        _s.themed_ss(self._lan_banner_lbl,
                     "font-size:11px; color:{INLINE_WARN_FG}; border:none; background:transparent;")
        dismiss = QPushButton("Dismiss")
        dismiss.setFixedHeight(22)
        _s.themed_ss(dismiss, "QPushButton {{ font-size:10px; color:{INLINE_WARN_FG}; background:transparent;"
            " border:1px solid {AMBER}; border-radius:3px; padding:0 8px; }}"
            "QPushButton:hover {{ color:{INLINE_WARN_FG}; background:{INLINE_WARN_BG}; }}"
            "QPushButton:pressed {{ background:{BG_HOVER}; color:{TEXT_PRIMARY}; }}")
        dismiss.clicked.connect(self._dismiss_lan_banner)
        row.addWidget(icon)
        row.addWidget(self._lan_banner_lbl, 1)
        row.addWidget(dismiss)
        self._stack.currentChanged.connect(self._show_lan_banner)
        return self._lan_banner

    def _show_lan_banner(self, *_page) -> None:
        """The banner speaks on every page but Home, where the verdict says it already."""
        if not hasattr(self, "_lan_banner"):
            return
        trouble = self._internet.trouble
        if trouble:
            what, todo = trouble
            if self._internet.on_a_network:
                todo = "NetSentinel can still scan your own network."
            self._lan_banner_lbl.setText(f"{what[0].upper()}{what[1:]}. {todo}")
        home = getattr(self, "_home_page", None)
        on_home = (getattr(self, "_nav_current_page_label", "") == L.HOME
                   and home is not None and home.shows_verdict())
        self._lan_banner.setVisible(bool(trouble) and not self._lan_banner_dismissed
                                    and not on_home)

    def _dismiss_lan_banner(self) -> None:
        self._lan_banner_dismissed = True
        self._show_lan_banner()
