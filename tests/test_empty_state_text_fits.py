"""Empty-state descriptions must show their whole text (RULE-UI2).

Each of these pages explains itself in a word-wrapped QLabel on the empty state of
a QStackedWidget. Added with `addWidget(em_desc, alignment=AlignCenter)`, the
layout gave the label its narrow sizeHint() width but only the height a full-width
block of the same text needs, so the text wrapped into more lines than fit and the
tail was cut off with no ellipsis: "monitoring TCP reachability." was missing on
the live Service Heartbeat page. The label centres its own text with
setAlignment(); the layout alignment is what broke it.

Same mechanism as tests/test_diagnosis_page.py::test_live_view_hint_shows_its_whole_text.
"""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtWidgets import QApplication, QLabel, QStackedWidget  # noqa: E402

from ui.monitor_state import _MonitorStateMixin  # noqa: E402
from ui.tabs_scan import _ScanTabsMixin  # noqa: E402

_PAGE_SIZE = (1200, 800)
# Before the fix the descriptions were 396-480 px wide on this page; spanning the
# column they are the page width less the layout margins.
_MIN_WIDTH = 800


class _FakeHost(_ScanTabsMixin):
    """Just enough Dashboard for the tab builders to run."""

    _stat_label = _MonitorStateMixin._stat_label

    def __init__(self) -> None:
        self._nav_rail_go_to = MagicMock()
        self._start_full_scan = MagicMock()


def _release(widget) -> None:
    try:
        widget.deleteLater()
    except RuntimeError:
        pass  # non-fatal — already deleted
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()


def _description(page, prefix: str) -> QLabel:
    labels = [lbl for lbl in page.findChildren(QLabel) if lbl.text().startswith(prefix)]
    assert len(labels) == 1, (prefix, [lbl.text()[:40] for lbl in page.findChildren(QLabel)])
    return labels[0]


def _assert_whole_text_shown(label: QLabel) -> None:
    assert label.wordWrap(), "the description is expected to word-wrap"
    assert label.width() >= _MIN_WIDTH, (
        f"description laid out {label.width()} px wide on a {_PAGE_SIZE[0]} px page — "
        "a word-wrapped QLabel added with addWidget(..., alignment=...) is sized at its "
        "narrow sizeHint() width (RULE-UI2). Add it without alignment=; setAlignment() "
        "already centres the text.")
    need = label.heightForWidth(label.width())
    assert label.height() >= need, (
        f"description is {label.height()} px tall but needs {need} px at width "
        f"{label.width()}: its last line(s) are clipped (RULE-UI2)")


@pytest.mark.parametrize("builder, prefix", [
    ("_build_m2_tab", "STP/BPDU frame capture"),
    ("_build_m3_tab", "Live packet capture measures"),
    ("_build_m4_tab", "No WiFi scan has been run yet."),
    ("_build_m5_tab", "Continuous RTT and DNS monitoring"),
])
def test_scan_tab_empty_state_shows_its_whole_description(builder, prefix):
    host = _FakeHost()
    stack = getattr(host, builder)()
    try:
        assert isinstance(stack, QStackedWidget)
        assert stack.currentIndex() == 0, "the empty state is page 0 until data arrives"
        stack.resize(*_PAGE_SIZE)
        stack.grab()  # lays the hidden widget out without show() (RULE-WIN5)
        _assert_whole_text_shown(_description(stack.widget(0), prefix))
    finally:
        _release(stack)


def test_service_heartbeat_empty_state_shows_its_whole_description(monkeypatch):
    # Never touch the real target list or a real socket (RULE-WIN6).
    monkeypatch.setattr("ui.pages.service_page.check_tcp",
                        lambda host, port, timeout=3.0: (True, 1.0, ""))
    monkeypatch.setattr("ui.pages.service_page.ServicePage._load_targets", lambda self: [])
    monkeypatch.setattr("ui.pages.service_page.ServicePage._save_targets", lambda self: None)
    from ui.pages.service_page import ServicePage
    page = ServicePage(store=None)
    try:
        assert page._content_stack.currentIndex() == 0
        page.resize(*_PAGE_SIZE)
        page.grab()
        label = _description(page._content_stack.widget(0), "No services configured.")
        _assert_whole_text_shown(label)
    finally:
        _release(page)


def test_an_ampersand_in_the_button_is_shown():
    """Qt reads a single "&" as a shortcut mark and drops it: "Scan  Grade"."""
    from PyQt6.QtWidgets import QPushButton
    from ui.widgets.empty_state_card import EmptyStateCard
    card = EmptyStateCard("◎", "t", "s", "w", "Scan & Grade")
    assert card.findChild(QPushButton).text() == "Scan && Grade"
    card.deleteLater()


def test_a_squeezed_empty_state_card_keeps_every_line():
    """Phase 4: on the Dashboard the Security Scan panel left the card 4 px short, and the last
    line of "What this page shows" lost the bottom of its letters. Spare room goes first."""
    from PyQt6.QtWidgets import QVBoxLayout, QWidget
    from ui.widgets.empty_state_card import EmptyStateCard
    host = QWidget()
    lay = QVBoxLayout(host)
    card = EmptyStateCard("⬡", "No scan results yet",
                          "Devices, network grade, active alerts, and stability metrics — all "
                          "updated live as scans run. Run a scan to populate this dashboard — "
                          "devices appear first, the full scan takes about a minute.",
                          "A single dashboard to know whether your network is healthy right now "
                          "without switching between pages.", "Scan my network →")
    lay.addWidget(card)
    host.show()
    QApplication.instance().processEvents()
    host.resize(800, card.sizeHint().height() - 6)    # a few pixels short of what it asks for
    QApplication.instance().processEvents()
    try:
        for lbl in card.findChildren(QLabel):
            if lbl.wordWrap() and lbl.text():
                assert lbl.height() >= lbl.heightForWidth(lbl.width()), (
                    lbl.text()[:30], lbl.height(), lbl.heightForWidth(lbl.width()))
    finally:
        _release(host)


def test_the_words_in_an_empty_table_stand_in_its_middle(qt_app):
    """They stood left of it: a label with a largest width goes to the left end of a wider column."""
    from PyQt6.QtWidgets import QTableWidget

    from ui.empty_state import EmptyStateOverlay
    table = QTableWidget(0, 3)
    overlay = EmptyStateOverlay(table, title="Not checked", subtitle="It needs your permission once. " * 5)
    table.resize(*_PAGE_SIZE)
    table.show()
    qt_app.processEvents()
    try:
        middle = table.viewport().width() / 2
        for label in (overlay._icon_lbl, overlay._title_lbl, overlay._sub_lbl):
            assert abs(label.geometry().center().x() - middle) <= 2, label.text()
        _assert_whole_text_shown(overlay._sub_lbl)
    finally:
        _release(table)


def test_a_table_that_goes_away_raises_nothing_in_its_words(qt_app, monkeypatch):
    """Qt still sends events while it deletes the table. What Python raises in there ends the whole program."""
    import sys

    from PyQt6.QtCore import QCoreApplication, QEvent
    from PyQt6.QtWidgets import QTableWidget

    from ui.empty_state import EmptyStateOverlay
    raised = []
    monkeypatch.setattr(sys, "excepthook", lambda kind, error, trace: raised.append(repr(error)))
    table = QTableWidget(0, 3)
    EmptyStateOverlay(table, title="Not checked")
    table.show()
    qt_app.processEvents()
    table.deleteLater()
    QCoreApplication.sendPostedEvents(table, QEvent.Type.DeferredDelete.value)
    assert raised == []
