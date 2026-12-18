"""First-run plan D1: an "&" in a page name shows on every button that names the page.

Qt hides a single "&" in button text (a shortcut marker): "DNS & Stability" showed as
"DNS  Stability". These buttons take their text from data and appear only in some states,
so tests/test_page_text_fit.py cannot reach them; each is built here with a name that has one.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QCheckBox, QPushButton

from tests.test_home_page import _cleanup_home_pages, _make_page  # noqa: F401 — autouse fixture


def _texts(widget, cls=QPushButton) -> list[str]:
    return [b.text() for b in widget.findChildren(cls)]


def test_home_next_step(qt_app):
    page = _make_page()
    page.set_suggestions([{"action_key": "dns", "text": "DNS is slow.", "priority": "high",
                           "action_label": "View DNS & Stability →", "target": "DNS & Stability"}])
    assert "View DNS && Stability →" in _texts(page)


def test_grade_breakdown_go_to(qt_app):
    from ui.widgets.home_session_widgets import _GradeBreakdownDialog
    dim = SimpleNamespace(name="Average Latency", grade="D", score=40, weight=1.0,
                          detail="", value="", summary="")
    dlg = _GradeBreakdownDialog("D", [dim])
    assert "Go to DNS && Stability →" in _texts(dlg)
    dlg.deleteLater()


def test_app_health_strip_button(qt_app):
    from modules.app_health import Condition
    from ui.widgets.app_health_strip import _ConditionRow
    cond = Condition(key="k", source="s", severity="warning", what="What", why="Why.",
                     next_step="Next.", cta_label="TLS & Exposure", detail="",
                     first_seen=0.0, last_seen=0.0, count=1)
    assert _ConditionRow(cond).cta_button.text() == "Open TLS && Exposure"


def test_diagnosis_finding(qt_app):
    from ui.pages.diagnosis_page import DiagnosisPage
    finding = SimpleNamespace(severity="WARNING", headline="DNS leak", remediation="",
                              category="DNS Leak Detected", evidence="", verify_step="")
    card = DiagnosisPage()._make_finding_card(finding)
    assert "Check DNS && Stability →" in _texts(card)


def test_dashboard_security_scan_choice(qt_app):
    from ui.widgets.overview_tile import _SecurityScanPanel
    assert "TLS && Exposure" in _texts(_SecurityScanPanel(), QCheckBox)
