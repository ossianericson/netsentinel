"""tools/first_run_walk.py: what it calls a problem, and that it can still see the app.

The walk itself takes four minutes and scans a network, so it is run by hand before a release.
Its eyes are tested on a real window in tests/_first_session_child.py
(``test_the_walk_tool_sees_what_it_must``).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import first_run_walk as walk  # noqa: E402

GOOD = {"problems": [], "disagreements": {"after the scan": []}, "devices": "15", "page": "Home",
        "popups": [], "times": {"the window can be used": 7.5}, "window": [0, 0, 1280, 672],
        "screen": [1280, 672], "scan_texts": ["Looking for devices…"], "other_counts": []}


def test_a_good_first_session_has_no_problems():
    first = {**GOOD, "popups": [{"at": 9.1, "kind": "tour", "text": "Step 1 of 5"}]}
    assert walk.problems_of(first, GOOD) == []
    said = walk.report(first, GOOD)
    assert "9.1 s  tour: Step 1 of 5" in said and "during the scan: Looking for devices…" in said


def test_what_the_two_starts_saw_is_a_problem():
    first = {**GOOD, "problems": ["the window starts off the screen, at 48, -42"],
             "disagreements": {"after the scan": ["count: home says 15, devices says 14"]}}
    found = walk.problems_of(first, GOOD)
    assert found == ["first start: the window starts off the screen, at 48, -42",
                     "first start, after the scan: count: home says 15, devices says 14"]


def test_the_second_start_must_remember_the_first():
    second = {**GOOD, "devices": "14", "page": "Devices",
              "popups": [{"at": 1, "kind": "tour", "text": "Step 1 of 5"}]}
    assert walk.problems_of(GOOD, second) == [
        "15 devices before the restart, 14 after it",
        "the second start opened Devices, not Home",
        "the tour came back on the second start"]


def test_a_start_that_wrote_nothing_did_not_finish():
    assert walk.problems_of({}, GOOD) == ["first start: it did not finish"]


def test_what_the_app_wrote_down_as_broken_is_a_problem(tmp_path):
    """Threat Intel raised on Windows only, on every new PC: the page looked finished, the log knew."""
    folder = tmp_path / "NetSentinel"
    folder.mkdir()
    (folder / "netsentinel_app.log").write_text(
        "2026-12-24 08:29:13 INFO     netsentinel: scan started\n"
        "2026-12-24 08:29:14 ERROR    modules.x: cycle failed\n"
        "2026-12-24 08:30:14 ERROR    modules.x: cycle failed\n", encoding="utf-8")
    (folder / "netsentinel_exceptions.log").write_text(
        "--- 2026-12-24 08:29:15 main\nTraceback (most recent call last):\n"
        '  File "C:\\\\app\\\\ui\\\\pages\\\\threat_intel_page.py", line 588, in _on_db_ready\n    x = 1\n'
        "OSError: [Errno 22] Invalid argument\n", encoding="utf-8")
    known: set = set()
    assert walk.errors_in(tmp_path, known) == [
        "ERROR modules.x: cycle failed",
        "OSError: [Errno 22] Invalid argument (threat_intel_page.py:588 in _on_db_ready)"]
    assert walk.errors_in(tmp_path, known) == [], "the second start is not blamed for the first"


def test_another_number_of_devices_is_pointed_out():
    texts = {"page-20-Uptime": ["17 devices monitored", "15 devices", "2 devices in Kitchen"]}
    assert walk.other_counts(texts, "15") == [
        ("page-20-Uptime", "17 devices monitored"), ("page-20-Uptime", "2 devices in Kitchen")]


def test_what_is_drawn_over_its_neighbour_or_cut_off_is_named(qt_app):
    from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget
    window = QWidget()
    window.resize(400, 300)
    page = QWidget(window)
    column = QVBoxLayout(page)
    for text in ("The first line", "The second line", "The third line"):
        label = QLabel(text)
        label.setFixedHeight(60)
        column.addWidget(label)
    page.resize(300, 220)
    window.show()
    qt_app.processEvents()
    assert walk.layout_faults(page) == []

    page.resize(300, 100)               # 180 px of labels
    column.itemAt(2).widget().setFixedWidth(30)
    qt_app.processEvents()
    faults = walk.layout_faults(page)
    assert any("'The first line' lies over 'The second line'" in f for f in faults), faults
    assert any("'The third line' is" in f and "too wide" in f for f in faults), faults
    assert any("'The third line' is cut off" in f for f in faults), faults
    window.deleteLater()
