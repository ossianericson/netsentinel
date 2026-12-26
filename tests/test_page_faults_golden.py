"""Golden tests from Phase F4 (session 26): faults seen in pictures of every changed page."""
from __future__ import annotations

import os
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QLabel, QSizePolicy  # noqa: E402


def test_service_diagnostics_shows_ok_failed_and_not_checked_in_colour(qt_app):
    """All four dots had the text colour: the table style set a colour on ::item, which wins."""
    from modules.service_diagnostics import LayerResult, ServiceDiagnosticResult
    from ui import styles
    from ui.pages.service_diagnostics_page import ServiceDiagnosticsPage

    page = ServiceDiagnosticsPage()
    page._update_results(ServiceDiagnosticResult(
        service_id="x", service_name="X", ts=1.0,
        dns=LayerResult(True, "Resolved in 12 ms"), reachability=LayerResult(False, "No answer"),
        latency=LayerResult(True, ""), path=LayerResult(), failure_layer="remote_outage"))
    table = page._layers_table
    assert [table.item(r, 1).text() for r in range(4)] == ["● OK", "● Failed", "—", "—"]
    assert table.item(1, 1).foreground().color().name().lower() == styles.RED.lower()
    item_rule = table.styleSheet().split("::item {")[1].split("}")[0]
    assert "color" not in item_rule.replace("border", "").split("padding")[0] and "; color:" not in item_rule


def test_a_failed_trend_analysis_does_not_read_as_no_data(qt_app):
    from ui.pages.trend_page import TrendPage
    page = TrendPage()
    page._on_error("database is locked")
    assert page._trend_stack.currentIndex() == 1
    assert "failed" in page._status_lbl.text().lower()


def test_hidden_charts_do_not_push_the_start_card_out_of_sight(qt_app):
    from ui.pages.app_traffic_page import AppTrafficPage
    page = AppTrafficPage()
    stack = page._content_stack
    assert stack.currentIndex() == 0
    assert stack.widget(1).sizePolicy().verticalPolicy() == QSizePolicy.Policy.Ignored
    stack.setCurrentIndex(1)
    assert stack.widget(1).sizePolicy().verticalPolicy() == QSizePolicy.Policy.Preferred


def test_every_alert_rule_description_wraps(qt_app):
    """One long line made the page scroll sideways and cut the text."""
    from ui.pages.notif_channel_panels import _ALERT_RULE_DEFS
    from ui.pages.notifications_page import NotificationsPage
    page = NotificationsPage()
    long = next(d for n, _t, d in _ALERT_RULE_DEFS if n == "Internet Down")
    label = next(w for w in page.findChildren(QLabel) if w.text() == long)
    assert label.wordWrap()


def _handler(name, *args):
    from tests.test_error_states_golden import _run
    return _run(*name, *args)


def test_a_storm_check_that_did_not_run_shows_no_zeros():
    from modules.storm_analyser import StormResult
    from ui.scan_enrichment import ScanEnrichmentMixin
    shown = {}

    class _Host(NS):
        def _update_stat(self, tile, value, color=None):
            shown[tile] = value

        def __getattr__(self, name):
            if name == "_monitor_overview_page":
                raise AttributeError(name)
            if name.endswith("_lbl"):
                return name
            return NS(setCurrentIndex=lambda *_: None, setRowCount=lambda *_: None, setText=lambda *_: None,
                      say=lambda *_: None, __call__=None)
    host = _Host(_update_overall_verdict=lambda: None, _show_correlator_inputs=lambda: None)
    ScanEnrichmentMixin._on_m3_result(host, StormResult(storm_level="UNKNOWN"))
    assert {shown[k] for k in ("_m3_bcast_lbl", "_m3_mcast_lbl", "_m3_ratio_lbl")} == {"—"}


def test_os_detection_counts_only_the_devices_it_could_read():
    from modules.os_fingerprint import OSGuess
    host = _handler(("wiring", "_on_os_result"), {"guesses": [
        OSGuess("192.168.1.2", 64, "Linux", "Medium"),
        OSGuess("192.168.1.3", -1, "Unknown", "", not_testable=True, not_testable_reason="No answer.")]})
    assert "1 of 2" in host.texts["_os_status"]


def test_heatmap_access_point_choice_is_not_squeezed_into_the_toolbar(qt_app):
    """The app's style gives every drop-down "min-width: 52px", which overrides the page's own
    fixed width: between eight buttons this one shrank to "My netw"."""
    from pathlib import Path
    from PyQt6.QtGui import QFont, QFontDatabase
    from PyQt6.QtWidgets import QWidget
    from ui import styles
    from ui.pages.wifi_heatmap_page import WifiHeatmapPage
    segoe = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "segoeui.ttf"
    own_font = qt_app.font()
    if segoe.exists():      # offscreen on Windows has no font until a test loads one
        QFontDatabase.addApplicationFont(str(segoe))
        qt_app.setFont(QFont("Segoe UI", 9))
    qt_app.setStyleSheet(styles.MAIN_STYLE + styles.get_app_qss())
    try:
        window = QWidget()
        page = WifiHeatmapPage(window)
        page.setGeometry(0, 0, 960, 700)    # the room the page has in a small window
        page._main_stack.setCurrentIndex(1)
        window.show()
        qt_app.processEvents()
        combo = page._ap_combo
        text = combo.fontMetrics().horizontalAdvance(combo.currentText())
        assert combo.width() > text, (combo.width(), text)
        needs = min(combo.sizeHint().width(), combo.maximumWidth())     # the text and the arrow
        assert combo.width() >= needs, (combo.width(), needs)
        window.hide()
    finally:
        qt_app.setStyleSheet("")
        qt_app.setFont(own_font)


def test_a_label_in_a_card_draws_no_frame_of_its_own(qt_app):
    """Qt sees a QLabel as a QFrame: "QFrame { border: ... }" on a card framed every text in it."""
    from PyQt6.QtWidgets import QFrame
    from ui.styles import themed_ss
    card, plain, own, button_like = QFrame(), QLabel("a"), QLabel("b"), QLabel("c")
    themed_ss(card, "QFrame {{ border: 1px solid {BORDER}; }}")
    themed_ss(plain, "color: {TEXT_PRIMARY};")
    themed_ss(own, "border: 1px solid {ACCENT};")
    themed_ss(button_like, "QLabel {{ color: {TEXT_PRIMARY}; }}")
    assert plain.styleSheet().startswith("border: none;")
    assert "background: transparent" in plain.styleSheet()
    assert "none" not in own.styleSheet() and "none" not in button_like.styleSheet()
    assert "none" not in card.styleSheet()


def test_a_card_title_does_not_break_the_line_under_it(qt_app):
    """The title inherits the header's background: once it lost its frame, it painted over the
    header's line. Seen in the pictures of Settings."""
    from ui.pages.settings_cards import _card
    card, body = _card("Configuration Status")
    body.addWidget(QLabel("text"))
    card.resize(600, 120)
    picture = card.grab().toImage()
    ratio = picture.devicePixelRatio()
    header = card.layout().itemAt(0).widget()
    y = int((header.geometry().bottom()) * ratio)
    line = {picture.pixelColor(int(x * ratio), y).name() for x in range(20, 580, 4)}
    assert len(line) == 1, line


@pytest.mark.parametrize("theme", ["Arctic Clean", "Midnight Pro"])
def test_the_keyboard_shortcuts_are_readable_in_both_themes(qt_app, theme):
    """They had the darkest blue in both: 3.0 to 1 on the dark card. Links have 4.4."""
    from PyQt6.QtGui import QColor
    from ui import styles
    from ui.pages.settings_cards import _SettingsCardsMixin

    def light(colour):
        parts = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
                 for c in (colour.redF(), colour.greenF(), colour.blueF())]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

    before = styles.get_active_theme_name()
    styles.apply_theme(theme)
    try:
        card = _SettingsCardsMixin()._build_shortcuts_card()
        keys = [lb for lb in card.findChildren(QLabel) if "Consolas" in lb.styleSheet()]
        assert len(keys) > 5
        colour = QColor(keys[0].styleSheet().split("color:")[1].split(";")[0])
        for ground in (styles.BG_CARD, styles.BG_ALT_ROW):
            a, b = sorted((light(colour), light(QColor(ground))))
            assert (b + 0.05) / (a + 0.05) > 4.3
    finally:
        styles.apply_theme(before)


def test_the_certificate_status_is_not_cut_off(qt_app, tmp_path):
    from modules.metric_store import MetricStore
    from ui.pages.cert_page import CertPage
    store = MetricStore(db_path=tmp_path / "c.db")
    store.record_cert_check("mail.example.com", 443, days_remaining=9, subject="m", issuer="i", not_after="2027-01-17")
    page = CertPage(store)
    page._populate(store.query_cert_status(hours=24))
    label = page._table.cellWidget(0, 2)
    assert page._table.columnWidth(2) >= label.sizeHint().width() + 10


def test_a_short_outage_is_visible_in_availability_history():
    """Each check was drawn 24 minutes wide, so the next ones painted over a 5-minute outage and
    every bar ran on for 24 minutes after the last check."""
    from ui.pages.history_page import availability_runs
    checks = [NS(ts=60 * m, state="DOWN" if 10 <= m < 15 else "UP") for m in range(30)]
    assert availability_runs(checks) == [(0, 600, "UP"), (600, 900, "DOWN"), (900, 1800, "UP")]
    asleep = [NS(ts=0, state="UP"), NS(ts=7200, state="UP")]          # two hours not measured
    assert availability_runs(asleep) == [(0, 60, "UP"), (7200, 7260, "UP")]
    assert availability_runs([]) == []


def test_availability_headline_counts_every_host_not_the_six_drawn(qt_app, tmp_path):
    """16 hosts, three phones out: it said 50 %, the average of the six hosts in the chart."""
    import time
    from modules.metric_store import MetricStore
    from ui.pages.history_page import _HistoryRefreshWorker
    store, now = MetricStore(db_path=tmp_path / "h.db"), int(time.time())
    for n in range(1, 11):
        for i in range(5):
            up = n > 3
            store.record_rtt(f"10.0.0.{n}", 10.0 * n if up else -1.0, ts=now - 600 + i * 60)
            store.record_device_state(ip=f"10.0.0.{n}", mac=None, hostname=None, state="UP" if up else "DOWN", ts=now - 600 + i * 60)
    data = _HistoryRefreshWorker(store, 1.0, "(all hosts)")._fetch()
    assert len(data["series_hosts"]) < 10 and len(data["uptime"]) == 10
    assert sum(data["uptime"].values()) / 10 == 70.0
    assert data["rtt_summary"] == (70.0, 40.0, 100.0)
    one = _HistoryRefreshWorker(store, 1.0, "10.0.0.5")._fetch()
    assert list(one["uptime"]) == ["10.0.0.5"] and one["rtt_summary"] == (50.0, 50.0, 50.0)


def test_chart_titles_and_legends_are_readable_in_both_themes(qt_app):
    """The titles had the table header's background colour: navy on black in the dark theme."""
    from ui import styles
    from ui.pages.history_page import _legend_colours, _style_ax
    from matplotlib.figure import Figure

    def light(colour):
        r, g, b = (int(colour.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4))
        return sum(w * (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
                   for w, c in ((0.2126, r), (0.7152, g), (0.0722, b)))

    def contrast(a, b):
        hi, lo = sorted((light(a), light(b)), reverse=True)
        return (hi + 0.05) / (lo + 0.05)
    before = styles.active_theme() if hasattr(styles, "active_theme") else None
    try:
        for name in styles.THEMES:
            styles.apply_theme(name)
            ax = Figure().add_subplot()
            _style_ax(ax, "T")
            assert contrast(ax.title.get_color(), styles.BG_CARD) > 4.5, name
            legend = _legend_colours()
            assert contrast(legend["labelcolor"], legend["facecolor"]) > 4.5, name
    finally:
        styles.apply_theme(before or styles.DEFAULT_THEME)


def test_home_automation_shows_the_device_names(qt_app):
    """Beside the detail panel the name column was squeezed to "…"."""
    from ui.pages.home_automation_page import HomeAutomationPage
    page = HomeAutomationPage()
    page.resize(1030, 760)
    page.show()
    qt_app.processEvents()
    assert page._tbl.columnWidth(1) >= 150 and page._tbl.columnWidth(0) >= 80
    page.hide()
