"""Tests for ui/widgets/quick_check_window.py (S8-2 quick-check floating window)."""
import pytest

try:
    from PyQt6.QtWidgets import QApplication
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)


def _window(problems=(), checked=True):
    from modules.health_score import network_verdict
    from ui.widgets.quick_check_window import QuickCheckWindow
    verdict = network_verdict("CLEAN", list(problems), checked=checked)
    return QuickCheckWindow(verdict=verdict, headline="All clear — x", problems=list(problems))


def _teardown(widget):
    try:
        widget.deleteLater()
    except RuntimeError:
        pass  # already destroyed — safe to skip
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()


def test_construct(qt_app):
    win = _window()
    assert (win.size().width(), win.size().height()) == (300, 200)
    assert win._headline_lbl.text() == "All clear — x"
    assert win._icon_lbl.text() == "✓"
    _teardown(win)


def test_nothing_checked_yet_shows_unknown_state(qt_app):
    win = _window(checked=False)
    assert win._icon_lbl.text() == "○"
    _teardown(win)


def test_shows_the_newest_open_problem(qt_app):
    win = _window([{"message": "older", "severity": "WARNING"},
                   {"message": "Host 192.168.1.5 is down", "severity": "CRITICAL"}])
    assert win._finding_lbl.text() == "Host 192.168.1.5 is down"
    assert win._icon_lbl.text() == "✗"
    _teardown(win)


def test_says_what_to_expect_when_there_is_no_problem(qt_app):
    win = _window()
    assert win._finding_lbl.text() != ""
    _teardown(win)


def test_close_button_closes_window(qt_app):
    win = _window()
    win.show()
    assert win.isVisible()
    win.close()
    assert not win.isVisible()
    _teardown(win)
