"""
G1 a/b (product-surface audit 2026-12-08) — a grade states what it covers.

Behaviour tests (RULE-T7) for ui/widgets/grade_coverage_box.py and every surface that
shows the grade. Before G1, one passing check (the owner's 2026-07-22 grades) gave an
"A", and an "N/A" grade would have rendered as a red "N" wherever ``grade[:1]`` was used.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from modules.network_benchmark import grade as bm_grade


def _pump():
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()


@pytest.fixture
def make(qt_app):
    made = []

    def _make(factory):
        w = factory()
        made.append(w)
        return w

    yield _make
    for w in made:
        try:
            w.deleteLater()
        except RuntimeError:
            pass  # non-fatal — widget may have already been destroyed
    _pump()


def _row_texts(box):
    """(names, button text) per row, in display order."""
    out = []
    for i in range(box._rows.count()):
        w = box._rows.itemAt(i).widget()
        if w is not None:
            out.append((w.property("names") or "", w.property("button") or ""))
    return out


ONE_OF_EIGHT_SKIPPED = [
    "Connection Uptime", "Average Latency", "Jitter (Call Quality)", "DNS Response Speed",
    "Download Speed", "Spanning Tree (STP) Health", "Broadcast Storm Level",
]


# ── helpers ────────────────────────────────────────────────────────────────────

def test_grade_letter():
    from ui.widgets.grade_coverage_box import grade_letter
    assert grade_letter("A") == "A"
    assert grade_letter("N/A") == "—"
    assert grade_letter("") == "—"


def test_score_line():
    from ui.widgets.grade_coverage_box import score_line
    assert score_line("A", 100.0, 6, 8) == "Score: 100/100 · 6 of 8 checks"
    assert score_line("A", 96.2, 8, 8) == "Score: 96/100 · all 8 checks"
    assert score_line("N/A", 0.0, 1, 8) == "Not enough data"


def test_missing_checks_are_grouped_by_the_tool_that_fills_them():
    from ui.widgets.grade_coverage_box import group_missing
    rows = group_missing(ONE_OF_EIGHT_SKIPPED)
    assert [(names, btn) for names, _h, btn, _a, _t in rows] == [
        (["Connection Uptime", "Average Latency", "Jitter (Call Quality)"], "Open Network Logger →"),
        (["DNS Response Speed"], "Run Health Check"),
        (["Download Speed"], "Run Speed Test"),
        (["Spanning Tree (STP) Health"], "Open Rogue Bridge (STP) →"),
        (["Broadcast Storm Level"], "Open Broadcast Storm →"),
    ]


def test_an_unknown_missing_name_is_listed_not_dropped():
    from ui.widgets.grade_coverage_box import group_missing
    rows = group_missing(["Something New"])
    assert rows == [(["Something New"], "", "", "", "")]


def test_every_button_target_is_a_registered_nav_label():
    """RULE-NAV3 — a label that routes nowhere fails silently."""
    from ui.nav.labels import NavLabel
    from ui.widgets.grade_coverage_box import NAVIGATE, _GROUPS
    targets = [t for _n, _h, _b, action, t in _GROUPS if action == NAVIGATE]
    assert targets and all(t in {m.value for m in NavLabel} for t in targets)


def test_groups_cover_every_graded_dimension():
    from modules.network_benchmark import _WEIGHTS
    from ui.widgets.grade_coverage_box import _GROUPS
    covered = {n for names, *_ in _GROUPS for n in names}
    assert covered == set(_WEIGHTS)


# ── the box ────────────────────────────────────────────────────────────────────

def test_box_lists_the_six_of_eight_grade(make):
    from ui.widgets.grade_coverage_box import GradeCoverageBox
    box = make(GradeCoverageBox)
    box.show()
    box.set_skipped(["Jitter (Call Quality)", "Download Speed"])
    _pump()
    assert box.isVisible()
    assert box._title.text() == "Not measured (2)"
    assert _row_texts(box) == [
        ("Jitter (Call Quality)", "Open Network Logger →"),
        ("Download Speed", "Run Speed Test"),
    ]


def test_box_hides_when_every_check_ran(make):
    from ui.widgets.grade_coverage_box import GradeCoverageBox
    box = make(GradeCoverageBox)
    box.show()
    box.set_skipped(["Download Speed"])
    box.set_skipped([])
    _pump()
    assert not box.isVisible()
    assert _row_texts(box) == []


def test_box_buttons_emit(make):
    from PyQt6.QtWidgets import QPushButton
    from ui.widgets.grade_coverage_box import GradeCoverageBox
    box = make(GradeCoverageBox)
    box.set_skipped(["Jitter (Call Quality)", "DNS Response Speed", "Download Speed"])
    navs, runs, speed = [], [], []
    box.navigate_to.connect(navs.append)
    box.health_check_requested.connect(lambda: runs.append(1))
    box.speed_test_requested.connect(lambda: speed.append(1))
    for btn in box.findChildren(QPushButton):
        btn.click()
    assert navs == ["Network Logger"]
    assert runs == [1]
    assert speed == [1], "Download is graded from a Speed Test, not the Health Check"


def test_health_check_button_shows_it_is_running(make):
    from ui.widgets.grade_coverage_box import GradeCoverageBox
    box = make(GradeCoverageBox)
    box.set_skipped(["DNS Response Speed"])
    box.set_health_check_running(True)
    assert not box._health_btn.isEnabled()
    assert box._health_btn.text() == "Running Health Check…"
    box.set_skipped(["DNS Response Speed"])      # a re-grade mid-run keeps the state
    assert not box._health_btn.isEnabled()
    box.set_health_check_running(False)
    assert box._health_btn.isEnabled()


def test_speed_test_button_shows_it_is_running(make):
    from ui.widgets.grade_coverage_box import GradeCoverageBox
    box = make(GradeCoverageBox)
    box.set_skipped(["Download Speed"])
    box.set_speed_test_running(True)
    assert not box._speed_btn.isEnabled()
    assert box._speed_btn.text() == "Running Speed Test…"
    box.set_skipped(["Download Speed"])          # a re-grade mid-run keeps the state
    assert not box._speed_btn.isEnabled()
    box.set_speed_test_running(False)
    assert box._speed_btn.isEnabled() and box._speed_btn.text() == "Run Speed Test"


# ── every other grade surface: "N/A" is "—", never a red "N" ───────────────────

def test_dashboard_tile_shows_dash_and_not_enough_data(make):
    from ui.widgets.overview_tile import NetworkGradeTile
    tile = make(NetworkGradeTile)
    tile.update_grade("N/A", 0.0, coverage=(1, 8))
    assert tile._grade_lbl.text() == "—"
    assert tile._sub_lbl.text() == "Not enough data · 1 of 8"
    tile.update_grade("A", 96.2)
    assert tile._grade_lbl.text() == "A"
    assert tile._sub_lbl.text() == "Score: 96 / 100"


def test_home_ring_shows_dash_in_neutral_colour(make):
    from ui.widgets.home_widgets import _GradeRing
    ring = make(_GradeRing)
    ring.set_grade("A", 100.0)
    ring.set_grade("N/A", 0.0)
    assert ring.text() == "—"
    assert ring._colour_role == "neutral"
    assert ring._arc_pct == 0.0


def test_tray_tooltip_grade_is_dash(make):
    from PyQt6.QtWidgets import QWidget
    from ui.system_tray import SystemTrayManager
    mgr = SystemTrayManager(make(QWidget))
    mgr.set_grade("N/A")
    assert mgr._grade == "—"
    mgr.set_grade("B")
    assert mgr._grade == "B"


def test_real_one_of_eight_grade_end_to_end_reaches_dash(make):
    """The owner's 2026-07-22 data through the real grader to the tile."""
    from ui.widgets.overview_tile import NetworkGradeTile
    result = bm_grade(risk_assessments=[SimpleNamespace(severity="INFO", insufficient_data=False)])
    tile = make(NetworkGradeTile)
    tile.update_grade(result.overall_grade, result.overall_score,
                      coverage=(len(result.dimensions), result.dimensions_total))
    assert tile._grade_lbl.text() == "—"
    assert tile._sub_lbl.text() == "Not enough data · 1 of 8"


def test_monitor_overview_grade_tile_shows_dash(make):
    from ui.pages.monitor_overview_page import MonitorOverviewPage
    page = make(MonitorOverviewPage)
    page.set_grade("N/A", 0.0)
    assert page._grade_tile._grade_circle.text() == "—"
    assert page._grade_tile._sub_lbl.text().startswith("Not enough data")
    page.set_grade("A", 96.0)
    assert page._grade_tile._grade_circle.text() == "A"
