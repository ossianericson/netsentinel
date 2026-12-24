"""
TimelinePage — reverse-chronological unified event feed (TIMELINE-1/2).

Synthesises events from existing MetricStore tables:
  • device_event  — device join/leave/change
  • alert_log     — fired alert rules
  • cve_lifecycle — CVE state changes
  • speed_test    — speed test completions

Source filter chips at the top let the user hide/show categories.
A "Today at a glance" pinned summary header shows counts for the current day.
"""
from __future__ import annotations

import calendar
import datetime
from typing import TYPE_CHECKING

from PyQt6.QtCore    import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
    QStackedWidget, QVBoxLayout, QWidget,
)

from ui.widgets.empty_state_card import EmptyStateCard
from ui.device_labels import (
    DeviceLabelResolver, alert_headline, device_event_words, device_name, resolve_alert_message,
)
from ui import styles as _s
from ui.styles import (
    alpha,
)


_SOURCE_PAGE_MAP = {
    "Devices":          "Devices",
    "Alerts":           "Notifications",
    "CVEs":             "CVE Tracker",
    "Speed Tests":      "Speed Test",
    "Device Changes":   "Devices",
    "Network Logger":   "Network Logger",
}

if TYPE_CHECKING:
    from modules.metric_store import MetricStore


# ── Source tags ────────────────────────────────────────────────────────────────

_SOURCE_DEVICE  = "Devices"
_SOURCE_ALERTS  = "Alerts"
_SOURCE_CVE     = "CVEs"
_SOURCE_SPEED   = "Speed Tests"
_SOURCE_CHANGES = "Device Changes"
_SOURCE_LOGGER  = "Network Logger"

# Token NAME strings (resolved live via getattr(_s, name)) — a bare-token dict
# would freeze at import and never follow a theme switch.
_SOURCE_COLORS = {
    _SOURCE_DEVICE:  "ACCENT",
    _SOURCE_ALERTS:  "AMBER",
    _SOURCE_CVE:     "RED",
    _SOURCE_SPEED:   "GREEN",
    _SOURCE_CHANGES: "TEXT_MUTED",
    _SOURCE_LOGGER:  "RED",
}


def _source_color(source: str) -> str:
    """Live theme colour for a timeline source tag."""
    return getattr(_s, _SOURCE_COLORS.get(source, "TEXT_MUTED"))


def _chip_style(source: str, active: bool) -> str:
    """Live QSS for a source filter chip (state-dependent, theme-live)."""
    if active:
        color = _source_color(source)
        return (
            f"QPushButton {{ font-size:10px; font-weight:bold; color:{color};"
            f" background:{alpha(color, 0x18)}; border:1px solid {color}; border-radius:10px;"
            f" padding:1px 10px; }}"
            f"QPushButton:hover {{ background:{alpha(color, 0x30)}; }}"
        )
    return (
        f"QPushButton {{ font-size:10px; color:{_s.TEXT_MUTED};"
        f" background:transparent; border:1px solid {_s.BORDER}; border-radius:10px;"
        f" padding:1px 10px; }}"
        f"QPushButton:hover {{ background:{_s.BG_HOVER}; }}"
    )


# ── Helpers ────────────────────────────────────────────────────────────────────

def _fmt_ts(ts: float) -> str:
    dt = datetime.datetime.fromtimestamp(ts)
    now = datetime.datetime.now()
    if dt.date() == now.date():
        return dt.strftime("%H:%M")
    elif (now.date() - dt.date()).days == 1:
        return f"Yesterday {dt.strftime('%H:%M')}"
    elif (now.date() - dt.date()).days < 7:
        return dt.strftime("%a %H:%M")
    return dt.strftime("%b %d, %H:%M")


def _date_label(ts: float) -> str:
    dt = datetime.datetime.fromtimestamp(ts)
    now = datetime.datetime.now()
    if dt.date() == now.date():
        return "Today"
    elif (now.date() - dt.date()).days == 1:
        return "Yesterday"
    return dt.strftime("%A, %B %d")


# ── Event data class ───────────────────────────────────────────────────────────

class _Ev:
    # `host` (Signal Quality Phase 5) is the device this event is about, when
    # the source knows one. It is not displayed — it exists so the 200-row cap
    # can weigh a claim by the device's importance tier (see _fetch_events).
    __slots__ = ("ts", "source", "title", "detail", "severity", "host")

    def __init__(self, ts: float, source: str, title: str,
                 detail: str = "", severity: str = "info", host: str = ""):
        self.ts       = ts
        self.source   = source
        self.title    = title
        self.detail   = detail
        self.severity = severity
        self.host     = host


# `_Ev.severity` is this page's own display vocabulary, not the alert engine's:
# rows built from device events and log outages use "warn"/"critical" directly,
# while rows built from alert_fired lowercase whatever the engine wrote. Mapping
# it here keeps modules/relevance.py free of a third vocabulary (RULE-A3) —
# anything unlisted falls through to relevance's own neutral default rather than
# being guessed at.
_EV_SEVERITY_TO_CLAIM = {"warn": "WARNING", "warning": "WARNING"}


def _ev_to_claim(ev: "_Ev", tiers=None):
    """Adapt one timeline row to a relevance.Claim.

    A page-local adapter because `_Ev` is a page-local shape — it merges six
    unrelated sources (device events, alerts, CVEs, speed tests, inventory
    changes, logger outages) into one row type that matches neither
    `alert_fired` nor `device_event`.
    """
    from modules.relevance import Claim
    sev = str(getattr(ev, "severity", "") or "").lower()
    host = str(getattr(ev, "host", "") or "")
    return Claim(
        ts=int(getattr(ev, "ts", 0) or 0),
        severity=_EV_SEVERITY_TO_CLAIM.get(sev, sev.upper()),
        rule_type=str(getattr(ev, "source", "") or ""),
        host=host,
        tier=(tiers or {}).get(host) if host else None,
        confidence=None,      # the merged feed carries no per-row evidence
        actionable=bool(host),
    )


# ── Reusable event row ─────────────────────────────────────────────────────────

class _EventRow(QFrame):
    """One timeline row: built once, re-filled by `apply()` on every render.

    Rebuilding these per 60 s tick was the confirmed native-RSS growth site —
    a QFrame plus up to four QLabels per event, hundreds of events per reload.
    """

    clicked = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._dest = ""
        _s.themed_ss(self, "QFrame {{ background:{BG_CARD}; border:none;"
            " border-bottom:1px solid {BORDER}; }}"
            "QFrame:hover {{ background:{BG_HOVER}; }}")

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 12, 0)
        lay.setSpacing(0)

        self._bar = QFrame()
        self._bar.setFixedWidth(3)
        lay.addWidget(self._bar)

        self._ts_lbl = QLabel()
        self._ts_lbl.setFixedWidth(80)
        self._ts_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        _s.themed_ss(self._ts_lbl, "font-size:10px; color:{TEXT_MUTED}; background:transparent; padding:0 8px;")
        lay.addWidget(self._ts_lbl)

        self._src_chip = QLabel()
        self._src_chip.setFixedWidth(96)
        self._src_chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._src_chip)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 6, 0, 6)
        text_col.setSpacing(1)
        self._title_lbl = QLabel()
        _s.themed_ss(self._title_lbl, "font-size:11px; color:{TEXT_PRIMARY}; background:transparent;")
        text_col.addWidget(self._title_lbl)
        self._detail_lbl = QLabel()
        _s.themed_ss(self._detail_lbl, "font-size:10px; color:{TEXT_MUTED}; background:transparent;")
        text_col.addWidget(self._detail_lbl)
        lay.addLayout(text_col, 1)

    def apply(self, ev: _Ev) -> None:
        """Re-point this row at `ev` — text and colours only, no construction."""
        self._dest = _SOURCE_PAGE_MAP.get(ev.source, "")
        self.setCursor(Qt.CursorShape.PointingHandCursor if self._dest
                       else Qt.CursorShape.ArrowCursor)

        src_color = _source_color(ev.source)
        self._bar.setStyleSheet(f"background:{src_color}; border:none;")
        self._ts_lbl.setText(_fmt_ts(ev.ts))
        self._src_chip.setText(ev.source)
        self._src_chip.setStyleSheet(
            f"font-size:9px; font-weight:bold; color:{src_color};"
            f" background:{alpha(src_color, 0x18)}; border:1px solid {alpha(src_color, 0x44)};"
            f" border-radius:8px; padding:1px 6px; margin:4px 6px;"
        )
        self._title_lbl.setText(ev.title)
        self._detail_lbl.setText(ev.detail)
        self._detail_lbl.setVisible(bool(ev.detail))

    def mousePressEvent(self, event) -> None:
        if self._dest:
            self.clicked.emit(self._dest)
        super().mousePressEvent(event)


# ── Page ──────────────────────────────────────────────────────────────────────

class TimelinePage(QWidget):
    navigate_to    = pyqtSignal(str)
    scan_requested = pyqtSignal()

    def __init__(self, store: "MetricStore", parent=None):
        super().__init__(parent)
        self._store   = store
        self._active_sources: set[str] = {
            _SOURCE_DEVICE, _SOURCE_ALERTS, _SOURCE_CVE, _SOURCE_SPEED,
            _SOURCE_CHANGES, _SOURCE_LOGGER,
        }
        self._events: list[_Ev] = []
        self._label_map: dict[str, str] = {}
        # Reusable row/header widgets. _render() used to tear down and
        # reconstruct every QFrame/QLabel from scratch on each 60 s tick —
        # confirmed via UMDH as the native RSS-growth driver (see project
        # memory). The pool grows to the largest simultaneous row/header
        # count ever needed, then _render() only re-applies text/colour to
        # existing widgets instead of constructing new ones.
        self._row_pool: list[_EventRow] = []
        self._header_pool: list[QLabel] = []
        self._empty_label: QLabel | None = None
        #: Falls back to known_device / OUI when no scan has fed a label map,
        #: so device-change rows name the device instead of showing a bare MAC.
        self._resolver = DeviceLabelResolver(store=store)
        self._tl_search_timer = QTimer(self)
        self._tl_search_timer.setSingleShot(True)
        self._tl_search_timer.setInterval(200)
        self._tl_search_timer.timeout.connect(self._render)
        self._setup_ui()

        # Auto-refresh every 60 s — deliberately NOT started here (RULE-WIN15).
        # This page is lazily constructed by the background page-builder shortly
        # after startup whether or not the user ever opens it, so starting the
        # timer at construction ran a full _reload() + table rebuild every 60 s
        # for the entire app session on a page nobody had looked at. showEvent()
        # starts it; hideEvent() stops it.
        self._timer = QTimer(self)
        self._timer.setInterval(60_000)
        self._timer.timeout.connect(self._reload)

    # ── UI ────────────────────────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        self.setObjectName("TimelinePage")
        _s.themed_ss(self, "QWidget#TimelinePage {{ background:{BG_DARK}; }}")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 0)
        outer.setSpacing(10)

        # Title
        from ui.widgets.page_header import PageHeaderBar
        _hdr = PageHeaderBar("Network Timeline", subtitle="A chronological log of all network events across all monitoring sources.")
        _hdr.show_first_visit_banner(
            "network_timeline",
            "Every device join/leave, alert, and CVE discovery lands here in one "
            "reverse-chronological feed — useful for reconstructing what happened around a "
            "specific time.",
        )
        outer.addWidget(_hdr)

        # ── TIMELINE-2: Today at a glance ─────────────────────────────────────
        self._glance = QFrame()
        _s.themed_ss(self._glance, "QFrame {{ background:{BG_CARD}; border:1px solid {BORDER}; border-radius:4px; }}")
        glance_lay = QHBoxLayout(self._glance)
        glance_lay.setContentsMargins(14, 8, 14, 8)
        glance_lay.setSpacing(12)

        _today_hdr = QLabel("TODAY AT A GLANCE")
        _today_hdr.setWordWrap(True)
        _s.themed_ss(_today_hdr, "font-size:9px; font-weight:bold; color:{TEXT_MUTED}; background:transparent;")
        glance_lay.addWidget(_today_hdr)

        self._glance_labels: dict[str, QLabel] = {}
        for key, label, cname in [
            ("alerts",   "Alerts",          "AMBER"),
            ("devices",  "Device Events",   "ACCENT"),
            ("cves",     "CVEs",            "RED"),
            ("speed",    "Speed Tests",     "GREEN"),
            ("changes",  "Device Changes",  "TEXT_MUTED"),
            ("outages",  "Log Outages",     "RED"),
        ]:
            tile = QLabel(f"<b>—</b> {label}")
            _s.themed_ss(tile, lambda c=cname: (
                f"font-size:11px; color:{getattr(_s, c)}; background:transparent; border:none;"
            ))
            glance_lay.addWidget(tile)
            self._glance_labels[key] = tile

        glance_lay.addStretch()
        outer.addWidget(self._glance)

        # ── Source filter chips ───────────────────────────────────────────────
        chip_row = QHBoxLayout()
        chip_row.setSpacing(6)
        chip_lbl = QLabel("Show:")
        _s.themed_ss(chip_lbl, "font-size:11px; color:{TEXT_MUTED}; background:transparent;")
        chip_row.addWidget(chip_lbl)

        self._chip_btns: dict[str, QPushButton] = {}
        for src in (_SOURCE_DEVICE, _SOURCE_ALERTS, _SOURCE_CVE, _SOURCE_SPEED,
                    _SOURCE_CHANGES, _SOURCE_LOGGER):
            btn = QPushButton(src)
            btn.setCheckable(True)
            btn.setChecked(True)
            btn.setFixedHeight(24)
            _s.themed_ss(btn, lambda s=src: _chip_style(s, True))
            btn.toggled.connect(lambda checked, s=src: self._on_chip_toggled(s, checked))
            chip_row.addWidget(btn)
            self._chip_btns[src] = btn

        chip_row.addStretch()

        self._tl_search = QLineEdit()
        self._tl_search.setPlaceholderText("Search events…")
        self._tl_search.setFixedHeight(24)
        self._tl_search.setMinimumWidth(120)
        self._tl_search.setMaximumWidth(180)
        _s.themed_ss(self._tl_search, "QLineEdit {{ border:1px solid {BORDER}; border-radius:3px; padding:0 6px;"
            " font-size:10px; color:{TEXT_PRIMARY}; background:{BG_CARD}; }}"
            "QLineEdit:focus {{ border-color:{ACCENT}; }}")
        self._tl_search.textChanged.connect(lambda: self._tl_search_timer.start())
        chip_row.addWidget(self._tl_search)

        self._tl_match_lbl = QLabel("")
        _s.themed_ss(self._tl_match_lbl, "font-size:10px; color:{TEXT_MUTED}; background:transparent;")
        chip_row.addWidget(self._tl_match_lbl)

        outer.addLayout(chip_row)

        # ── Content stack: page 0 = empty state, page 1 = event feed ────────────
        self._feed_stack = QStackedWidget()

        # Page 0 — empty state
        _empty = EmptyStateCard(
            icon="≡",
            title="No events yet",
            what_it_shows=(
                "A reverse-chronological log of device joins/leaves, fired alerts, "
                "CVE discoveries, and speed test completions — all in one place."
            ),
            why_it_matters=(
                "The timeline is your audit trail — run a scan to populate it "
                "and leave the logger on to capture events as they happen."
            ),
            btn_label="Run a scan →",
        )
        _empty.clicked.connect(self.scan_requested.emit)
        self._feed_stack.addWidget(_empty)

        # Page 1 — scrollable event feed
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("background:transparent;")

        self._feed_container = QWidget()
        self._feed_container.setStyleSheet("background:transparent;")
        self._feed_layout = QVBoxLayout(self._feed_container)
        self._feed_layout.setContentsMargins(0, 0, 0, 20)
        self._feed_layout.setSpacing(0)
        self._feed_layout.addStretch()

        scroll.setWidget(self._feed_container)
        self._feed_stack.addWidget(scroll)

        outer.addWidget(self._feed_stack, 1)

        self._reload()

    # ── External label map (from scan result) ───────────────────────────────

    def set_label_map(self, label_map: dict) -> None:
        """Pass MAC→display-name mapping from latest scan result."""
        self._label_map = dict(label_map)
        self._resolver.set_label_map(self._label_map)
        self._reload()

    # ── Data loading ──────────────────────────────────────────────────────────

    def _reload(self) -> None:
        self._events = self._fetch_events()
        if self._events:
            self._feed_stack.setCurrentIndex(1)
        self._render()
        self._update_glance()

    def _fetch_events(self) -> list[_Ev]:
        events: list[_Ev] = []

        # Device events
        if _SOURCE_DEVICE in self._active_sources:
            try:
                names: dict = {}
                for e in self._store.query_device_events(hours=168):
                    if (e.ip, e.mac) not in names:
                        names[e.ip, e.mac] = device_name(self._store, e.ip, e.mac)
                    words, token = device_event_words(e.event_type)
                    events.append(_Ev(
                        ts     = e.ts,
                        source = _SOURCE_DEVICE,
                        title  = f"{names[e.ip, e.mac]} {words}",
                        detail = " · ".join(x for x in (e.ip, e.detail) if x),
                        severity = "info" if token == "GREEN" else "warn",
                        host   = e.ip or e.mac or "",
                    ))
            except Exception:
                pass  # non-fatal

        # Alerts
        if _SOURCE_ALERTS in self._active_sources:
            try:
                for a in self._store.get_recent_alerts(hours=168, limit=500):
                    sev = str(a.get("severity", "info")).lower()
                    msg = resolve_alert_message(self._resolver, a.get("host"), a.get("message") or "")
                    head = alert_headline(msg)
                    events.append(_Ev(
                        ts     = float(a.get("ts", 0)),
                        source = _SOURCE_ALERTS,
                        title  = head or str(a.get("rule_name") or "Alert"),
                        detail = msg[len(head):].strip() or str(a.get("rule_name") or ""),
                        severity = sev,
                        host   = str(a.get("host", "") or ""),
                    ))
            except Exception:
                pass  # non-fatal

        # CVEs
        if _SOURCE_CVE in self._active_sources:
            try:
                for c in (self._store.list_cve_lifecycles() or []):
                    ts_val = c.get("discovered_ts") or c.get("ts") or 0
                    try:
                        ts_val = float(ts_val)
                    except Exception:
                        ts_val = 0.0
                    if ts_val == 0.0:
                        continue
                    events.append(_Ev(
                        ts     = ts_val,
                        source = _SOURCE_CVE,
                        title  = f"CVE {c.get('cve_id','?')}: {c.get('service','')}",
                        detail = f"Severity: {c.get('severity','?')}  Status: {c.get('status','?')}",
                        severity = "critical",
                    ))
            except Exception:
                pass  # non-fatal

        # Speed tests
        if _SOURCE_SPEED in self._active_sources:
            try:
                for p in self._store.query_speed_test_history(hours=168, limit=50):
                    dl = f"{p.download_mbps:.1f}" if p.download_mbps else "?"
                    ul = f"{p.upload_mbps:.1f}"   if p.upload_mbps   else "?"
                    events.append(_Ev(
                        ts     = p.ts,
                        source = _SOURCE_SPEED,
                        title  = f"Speed test: ↓{dl} ↑{ul} Mbps",
                        detail = p.server_name or "",
                        severity = "info",
                    ))
            except Exception:
                pass  # non-fatal

        # Device change audit events
        if _SOURCE_CHANGES in self._active_sources:
            try:
                from modules.device_tracker import get_all_device_events as _get_dev_ev
                _CHANGE_LABELS = {
                    "ip_changed":        "IP changed",
                    "hostname_changed":  "Hostname changed",
                    "class_changed":     "Type identified",
                    "vendor_changed":    "Vendor resolved",
                    "first_seen":        "First seen",
                    "went_offline":      "Went offline",
                    "came_online":       "Came online",
                    "annotation_changed": "Annotation updated",
                }
                for ev in _get_dev_ev(self._store, limit=500, hours=168):
                    _ts_str = ev.get("ts", "")
                    try:
                        # device_events.ts is written in UTC
                        # (metric_store_writes_device.py uses datetime.utcnow()), so a
                        # naive .timestamp() would re-read it as LOCAL time and shift
                        # every row by the full offset — -5:30 in India, -9:30 in
                        # Adelaide — dropping events out of "Today at a glance".
                        # timegm() reads the struct as UTC, matching inventory_page.py.
                        _ts = calendar.timegm(
                            datetime.datetime.strptime(
                                str(_ts_str), "%Y-%m-%d %H:%M:%S"
                            ).timetuple()
                        )
                    except Exception:
                        continue
                    _etype = ev.get("event_type", "")
                    _label = _CHANGE_LABELS.get(_etype, _etype)
                    _mac   = ev.get("mac", "?")
                    _old   = ev.get("old_value", "")
                    _new   = ev.get("new_value", "")
                    _src   = ev.get("source", "")
                    _detail = (f"{_old} → {_new}" if _old and _new else (_new or _src))
                    _name  = self._resolver.label_for(_mac)[:40] if _mac != "?" else _mac
                    events.append(_Ev(
                        ts     = _ts,
                        source = _SOURCE_CHANGES,
                        title  = f"{_label}: {_name}",
                        detail = _detail,
                        severity = "info",
                    ))
            except Exception:
                pass  # non-fatal

        # Network Logger outages
        if _SOURCE_LOGGER in self._active_sources:
            try:
                from modules.network_log_writer import list_log_files, load_log_file
                _cutoff = datetime.datetime.now().timestamp() - 7 * 86400
                for _lf in list_log_files()[:14]:  # at most ~2 weeks of files
                    try:
                        _summary = load_log_file(_lf)
                        for _o in _summary.outages:
                            # network_logger writes this T-separated
                            # ("%Y-%m-%dT%H:%M:%S"), so the space-separated format
                            # never matched, the ValueError was swallowed, and the
                            # "Network Logger outages" source yielded zero events on
                            # every run, everywhere. network_log_writer.py already
                            # tries both forms; mirror it.
                            _ts = None
                            for _fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
                                try:
                                    _ts = datetime.datetime.strptime(
                                        str(_o.start), _fmt
                                    ).timestamp()
                                    break
                                except ValueError:
                                    continue
                            if _ts is None:
                                continue
                            if _ts < _cutoff:
                                continue
                            _dur = int(_o.duration_s)
                            _dur_str = (f"{_dur // 60}m {_dur % 60}s" if _dur >= 60
                                        else f"{_dur}s")
                            events.append(_Ev(
                                ts       = _ts,
                                source   = _SOURCE_LOGGER,
                                title    = f"Outage: {_o.host} — {_dur_str}",
                                detail   = (
                                    f"{_o.consecutive_fails} consecutive failures"
                                    + (f", peak {_o.peak_latency_ms:.0f} ms"
                                       if _o.peak_latency_ms > 0 else "")
                                ),
                                severity = "critical",
                            ))
                    except Exception:
                        pass  # skip unreadable log files
            except Exception:
                pass  # non-fatal — log dir may not exist yet

        # Signal Quality Phase 5 — relevance decides WHICH 200 survive; the
        # timeline stays chronological. The cap was always a relevance
        # judgement, it was just being made by accident as "whichever happen to
        # be newest", so a chatty source could push a gateway outage off the
        # page entirely. Display order is untouched: a record that is not in
        # time order is not a record.
        from ui.claim_ranking import top_by_relevance
        return top_by_relevance(
            events, _ev_to_claim, self._store, limit=200, key=lambda e: e.ts,
        )

    # ── Rendering ─────────────────────────────────────────────────────────────

    def _render(self) -> None:
        # Detach everything from the layout WITHOUT destroying it — the row and
        # header widgets are pooled and re-filled below. Rebuilding them here
        # every 60 s tick was the confirmed native-memory growth site.
        while self._feed_layout.count() > 1:
            self._feed_layout.takeAt(0)

        visible = [e for e in self._events if e.source in self._active_sources]

        q = self._tl_search.text().strip().lower() if hasattr(self, "_tl_search") else ""
        if q:
            visible = [
                e for e in visible
                if q in e.title.lower() or q in e.detail.lower() or q in e.host.lower()
            ]
            total = sum(1 for e in self._events if e.source in self._active_sources)
            self._tl_match_lbl.setText(f"{len(visible)} / {total}")
        else:
            if hasattr(self, "_tl_match_lbl"):
                self._tl_match_lbl.setText("")

        if not visible:
            msg = "No events match your search." if q else "No events in the last 7 days."
            empty = self._empty_label
            if empty is None:
                empty = QLabel(self._feed_container)
                empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
                _s.themed_ss(empty, "font-size:12px; color:{TEXT_MUTED}; padding:40px; background:transparent;")
                self._empty_label = empty
            empty.setText(msg)
            self._feed_layout.insertWidget(0, empty)
            empty.show()
            self._hide_unused_pool(0, 0)
            return

        rows_used = 0
        headers_used = 0
        last_date = ""
        for ev in visible:
            date_str = _date_label(ev.ts)
            if date_str != last_date:
                last_date = date_str
                hdr = self._header_widget(headers_used)
                headers_used += 1
                hdr.setText(date_str.upper())
                self._feed_layout.insertWidget(self._feed_layout.count() - 1, hdr)
                hdr.show()

            row = self._row_widget(rows_used)
            rows_used += 1
            row.apply(ev)
            self._feed_layout.insertWidget(self._feed_layout.count() - 1, row)
            row.show()

        self._hide_unused_pool(rows_used, headers_used)
        if self._empty_label is not None:
            self._empty_label.hide()

    def _row_widget(self, index: int) -> _EventRow:
        """Pooled event row at `index`, growing the pool only when needed."""
        while len(self._row_pool) <= index:
            row = _EventRow(self._feed_container)
            row.clicked.connect(self.navigate_to)
            self._row_pool.append(row)
        return self._row_pool[index]

    def _header_widget(self, index: int) -> QLabel:
        """Pooled date-separator label at `index`."""
        while len(self._header_pool) <= index:
            hdr = QLabel(self._feed_container)
            _s.themed_ss(hdr, "font-size:9px; font-weight:bold; color:{TEXT_MUTED};"
                " background:transparent; padding:12px 0 4px 0;")
            self._header_pool.append(hdr)
        return self._header_pool[index]

    def _hide_unused_pool(self, rows_used: int, headers_used: int) -> None:
        """Hide pooled widgets this render didn't need (they stay re-usable)."""
        for row in self._row_pool[rows_used:]:
            row.hide()
        for hdr in self._header_pool[headers_used:]:
            hdr.hide()

    # ── Today at a glance ─────────────────────────────────────────────────────

    def _update_glance(self) -> None:
        today_start = datetime.datetime.now().replace(
            hour=0, minute=0, second=0, microsecond=0
        ).timestamp()

        today = [e for e in self._events if e.ts >= today_start]
        alerts  = sum(1 for e in today if e.source == _SOURCE_ALERTS)
        devices = sum(1 for e in today if e.source == _SOURCE_DEVICE)
        cves    = sum(1 for e in today if e.source == _SOURCE_CVE)
        speed   = sum(1 for e in today if e.source == _SOURCE_SPEED)
        changes = sum(1 for e in today if e.source == _SOURCE_CHANGES)
        outages = sum(1 for e in today if e.source == _SOURCE_LOGGER)

        self._glance_labels["alerts"].setText(f"<b>{alerts}</b> Alerts")
        self._glance_labels["devices"].setText(f"<b>{devices}</b> Device Events")
        self._glance_labels["cves"].setText(f"<b>{cves}</b> CVEs")
        self._glance_labels["speed"].setText(f"<b>{speed}</b> Speed Tests")
        self._glance_labels["changes"].setText(f"<b>{changes}</b> Device Changes")
        self._glance_labels["outages"].setText(f"<b>{outages}</b> Log Outages")

    # ── Chip interaction ──────────────────────────────────────────────────────

    def _on_chip_toggled(self, source: str, checked: bool) -> None:
        if checked:
            self._active_sources.add(source)
        else:
            self._active_sources.discard(source)
        _s.themed_ss(self._chip_btns[source],
                     lambda s=source, a=checked: _chip_style(s, a))
        self._render()
        self._update_glance()

    # ── Theme ─────────────────────────────────────────────────────────────────

    def refresh_theme(self) -> None:
        """Re-render so per-row colours follow the theme.

        Persistent chrome (chips, glance tiles, headers) re-styles itself via
        themed_ss; the per-source bar/chip colours are raw stylesheets applied
        in _EventRow.apply(), so they only follow a theme switch on a re-render.
        """
        self._render()

    # ── showEvent ─────────────────────────────────────────────────────────────

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._reload()
        if not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event) -> None:
        """Stop the 60 s auto-refresh while the page isn't visible (RULE-WIN15).

        Each _reload() re-queries the store and re-renders the whole feed —
        hundreds of rows. Rows are pooled rather than rebuilt now, but the
        query and the restyle pass are still pure churn on a hidden page.
        """
        self._timer.stop()
        super().hideEvent(event)
