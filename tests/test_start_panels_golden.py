"""What a page shows before it has anything to show, and what its first button does (2.9.3).

The fields of TLS & Exposure stood below the button that reads them, outside its panel. The start
panel of Custom Triggers broke its lines twice. Three pages started a scan of the whole network
with a click on something else (RULE-UX5). Some table headers were as bright as a button.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtCore import QPoint  # noqa: E402
from PyQt6.QtWidgets import QLabel, QLineEdit, QPushButton, QSpinBox  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def shown(qt_app):
    """Shows a page as wide as on a laptop, and takes it away again."""
    made = []

    def show(page):
        made.append(page)
        page.resize(1000, 560)
        page.show()
        for _ in range(5):
            qt_app.processEvents()
        return page

    yield show
    for page in made:
        page.close()
        page.deleteLater()
    for _ in range(3):
        qt_app.processEvents()


def _button(page, words):
    return next(b for b in page.findChildren(QPushButton) if words in b.text())


def _top(page, widget) -> int:
    return widget.mapTo(page, QPoint(0, 0)).y()


def _inside(outer, widget) -> bool:
    return outer.rect().contains(widget.mapTo(outer, QPoint(0, 0))) and outer.rect().contains(
        widget.mapTo(outer, QPoint(widget.width() - 1, widget.height() - 1)))


# ── TLS & Exposure ────────────────────────────────────────────────────────────

def test_the_fields_of_tls_stand_above_the_button_that_reads_them(shown, monkeypatch):
    from ui.pages.cert_page import CertPage
    monkeypatch.setattr(CertPage, "_load_targets", lambda self: [])
    monkeypatch.setattr(CertPage, "_save_targets", lambda self: None)
    page = shown(CertPage(store=None))
    add = _button(page, "Add Host")
    host = next(f for f in page.findChildren(QLineEdit) if f.isVisible() and "example.com" in f.placeholderText())
    port = next(s for s in page.findChildren(QSpinBox) if s.isVisible())
    panel = add.parentWidget()
    assert panel.width() < 600, "the panel, not the page"
    for field in (host, port):
        assert _top(page, field) + field.height() <= _top(page, add), "below the button that reads it"
        assert _inside(panel, field), "outside the panel"
    # A frame from the panel makes the +/- of a number field dead under Windows 11 (style_spinbox()).
    assert "QWidget {" not in panel.styleSheet() and "QWidget{" not in panel.styleSheet()

    add.click()             # nothing typed yet
    assert page.focusWidget() is host and page._configured == []
    host.setText("nas.local")
    add.click()
    assert [t["host"] for t in page._configured] == ["nas.local"]


# ── Lines, headers ────────────────────────────────────────────────────────────

def test_the_text_of_custom_triggers_breaks_only_where_the_panel_ends(shown):
    from ui.pages.trigger_builder_page import TriggerBuilderPage
    page = shown(TriggerBuilderPage(store=None))
    text = next(lbl for lbl in page.findChildren(QLabel) if "Custom triggers alert you" in lbl.text())
    assert "\n" not in text.text()
    assert text.width() > 240, "a narrow column in the middle of a wide panel"


def test_no_table_header_is_as_bright_as_a_button():
    bright = []
    for path in sorted((ROOT / "ui").rglob("*.py")):
        sheet = path.read_text(encoding="utf-8")
        if re.search(r"QHeaderView::section\s*\{+[^;]*background(-color)?:\s*\{(_s\.)?ACCENT\}", sheet):
            bright.append(path.name)
    assert not bright, "a header uses TH_BG and TH_TEXT (RULE 1)"


# ── A click that says one thing does one thing (RULE-UX5) ─────────────────────

def _scans(page) -> list:
    asked = []
    page.scan_requested.connect(lambda: asked.append(1))
    return asked


def test_a_first_trigger_starts_no_scan(shown, monkeypatch):
    from ui.pages.trigger_builder_page import TriggerBuilderPage
    page = shown(TriggerBuilderPage(store=None))
    opened = []
    monkeypatch.setattr("ui.pages.trigger_builder_page.run_dialog", lambda dlg: opened.append(dlg) or 0)
    asked = _scans(page)
    _button(page, "Alert when host goes down").click()
    assert opened and not asked


def test_a_first_service_starts_no_scan(shown, monkeypatch):
    from ui.pages.service_page import ServicePage
    monkeypatch.setattr(ServicePage, "_probe_and_add",
                        lambda self, host, port, label, done: (done(True), True)[1], raising=True)
    page = shown(ServicePage(store=None))
    asked, checks = _scans(page), []
    page.check_now_requested.connect(lambda: checks.append(1))
    add = next(b for b in page.findChildren(QPushButton) if b.isVisible() and b.text() == "Add Service")
    add.click()
    assert checks and not asked


def test_an_exercise_starts_no_scan_beside_its_own_measurement(shown):
    from modules.lab_scenarios import SCENARIOS
    from ui.pages.lab_mode_page import LabModePage
    page = shown(LabModePage(store=None))
    asked = _scans(page)
    page._on_start_requested(SCENARIOS[0])
    assert page._scenario is SCENARIOS[0] and not asked


def test_an_exercise_about_the_devices_says_when_none_is_known(tmp_path):
    from modules.metric_store import MetricStore
    from ui.pages import lab_mode_page
    store = MetricStore(db_path=tmp_path / "lab.db")
    worker_class = next(c for c in vars(lab_mode_page).values() if hasattr(c, "_run_subnet"))
    worker = worker_class("subnet", store=store)
    told = []
    worker.finished.connect(told.append)
    worker._run_subnet()
    store.close()
    assert told[0]["ok"] is False and "Scan" in told[0]["summary"], told[0]["summary"]
    worker.deleteLater()
