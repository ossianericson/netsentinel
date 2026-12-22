"""Subprocess child for tests/test_first_session.py — the first session in a real Dashboard.

A Dashboard cannot be built inside pytest (RULE-TP4-DASH); see tests/_lazy_pages_child.py
for the exit-code contract this file follows.
"""
from __future__ import annotations

import os
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests._hermetic_qsettings import install as _install_hermetic_qsettings  # noqa: E402

_install_hermetic_qsettings()   # RULE-T8

from tests._hermetic_keyring import install as _install_hermetic_keyring  # noqa: E402

_install_hermetic_keyring()     # RULE-T8

from tests._hermetic_network import install as _install_hermetic_network  # noqa: E402

_install_hermetic_network()     # no live speed-test server fetch (trust week S9)

from tests import _one_truth_child as _base  # noqa: E402

from PyQt6.QtCore import QObject, QSettings, pyqtSignal  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QLabel, QPushButton  # noqa: E402

from ui.nav.labels import NavLabel as L  # noqa: E402


# How long a slow runner may take to get where it should. A test that passes never waits it out.
_LIMIT_S = 20.0


def _until(ready) -> None:
    """Let the app run until ``ready()``, or until the limit; the assert that follows decides.

    A fixed wait is right only where a test proves that nothing happens. Where something
    has to happen, it fails on a busy Windows runner (run 51100052834).
    """
    end = time.monotonic() + _LIMIT_S
    while not ready() and time.monotonic() < end:
        QTest.qWait(20)


def _arrived(dash, label=None) -> bool:
    """The page is on screen and neither the page fade nor the menu's slide is running.

    Ask for the page after a click in the menu, never for the highlight: the menu highlights
    the item at once and opens its page 120 ms later (``_FlyoutPanel._on_item_clicked``), so
    a test that goes by the highlight runs ahead of the click.
    """
    from PyQt6.QtCore import QAbstractAnimation
    running = QAbstractAnimation.State.Running
    page = dash._nav_current_page_label
    fade = dash._fade_anim
    return ((label is None or page == label)
            and dash._stack.currentWidget() is dash._nav_label_to_widget.get(page)
            and (fade is None or fade.state() != running)
            and dash._nav_flyout._anim.state() != running)


def _go(dash, label) -> None:
    dash._nav_rail_go_to(label)
    _until(lambda: _arrived(dash, label))


def _build():
    dash, store = _base._build()
    dash._rebuild_nav_for_mode()
    QTest.qWait(50)
    _until(lambda: _arrived(dash))
    return dash, store


def _menu(dash) -> tuple[str, list[str]]:
    """(section highlighted on the rail, pages the open menu highlights)."""
    rail = [n for n, b in dash._nav_rail_buttons.items() if b.isChecked()]
    assert len(rail) <= 1, rail
    return (rail[0] if rail else "",
            [n for n, b in dash._nav_flyout._items.items() if b.isChecked()])


# ── B6: the menu matches the page ─────────────────────────────────────────────

def test_the_menu_follows_a_page_opened_from_anywhere() -> None:
    dash, _ = _build()
    dash._nav_rail_toggle("Extend")
    _until(lambda: _arrived(dash))
    _go(dash, L.DASHBOARD)
    assert _menu(dash) == ("Getting Started", [L.DASHBOARD])
    dash._nav_deep_link_go_to(L.DEVICES)
    _until(lambda: _arrived(dash, L.DEVICES))
    assert _menu(dash) == ("Discover", [L.DEVICES])
    dash._nav_go_back()
    _until(lambda: _arrived(dash, L.DASHBOARD))
    assert _menu(dash) == ("Getting Started", [L.DASHBOARD])
    dash.close()


def test_the_users_own_menu_clicks_are_left_alone() -> None:
    dash, _ = _build()
    _go(dash, L.HOME)
    # Browsing a section does not move the page, and the menu stays where the user put it.
    dash._nav_rail_toggle("Monitor")
    QTest.qWait(250)
    assert dash._nav_current_page_label == L.HOME
    items = dict(dash._nav_flyout._items)
    items[L.UPTIME_SLA].click()
    _until(lambda: _arrived(dash, L.UPTIME_SLA))
    QTest.qWait(250)                # and nothing rebuilds the menu afterwards
    assert _menu(dash) == ("Monitor", [L.UPTIME_SLA])
    assert dash._nav_flyout._items == items, "the menu was rebuilt under the user's click"
    # "Recent" lists pages of several sections; a click there keeps it open.
    _go(dash, L.DEVICES)
    dash._toggle_recent_pages_flyout()
    _until(lambda: _arrived(dash))
    dash._nav_flyout._items[L.UPTIME_SLA].click()
    _until(lambda: _arrived(dash, L.UPTIME_SLA))
    QTest.qWait(250)                # it stays open
    assert dash._nav_open_section == "__recent__"
    assert _menu(dash) == ("", [L.UPTIME_SLA]), _menu(dash)
    dash.close()


def test_a_closed_menu_stays_closed() -> None:
    dash, _ = _build()
    dash._on_canvas_click()
    _until(lambda: _arrived(dash) and dash._nav_flyout.maximumWidth() == 0)
    _go(dash, L.DEVICES)
    QTest.qWait(250)                # closed, and still closed after the page change settles
    assert dash._nav_flyout.maximumWidth() == 0
    dash.close()


def test_a_click_while_the_menu_slides_open_closes_it() -> None:
    """The slide had not reached its first frame (width still 0), so the click was ignored
    and the menu finished opening. Seen on a slow macOS runner."""
    dash, _ = _build()
    dash._on_canvas_click()
    _until(lambda: _arrived(dash) and dash._nav_flyout.maximumWidth() == 0)
    assert dash._nav_flyout.maximumWidth() == 0
    dash._nav_rail_toggle("Extend")     # starts the slide; no event loop has run yet
    assert dash._nav_flyout.is_open and dash._nav_flyout.maximumWidth() == 0
    dash._on_canvas_click()
    QTest.qWait(400)                    # long enough for the menu to open after all
    _until(lambda: _arrived(dash))
    assert dash._nav_flyout.maximumWidth() == 0
    assert not dash._nav_flyout.is_open
    dash.close()


# ── B2/B3: one tour ───────────────────────────────────────────────────────────

class _FakePreScan(QObject):
    status, done, error = pyqtSignal(str), pyqtSignal(), pyqtSignal(str)
    started: list = []

    def __init__(self, **_k):
        super().__init__()

    def start(self):
        self.started.append(self)


def _qs() -> QSettings:
    return QSettings("NetSentinel", "NetSentinel")


def _first_launch(*, confirm=lambda: True, tour=True):
    """A shown Dashboard on an empty profile, up to the tour's first card. ``tour=False``:
    no card is expected, so the time in which one would come has to pass."""
    from ui.dashboard import Dashboard
    import workers.scan_worker as sw
    sw.PreScanWorker = _FakePreScan
    Dashboard._maybe_confirm_scan_environment = lambda self: confirm()
    from ui import guided_tour
    guided_tour._FIRST_CARD_DELAY_MS = 50
    dash, store = _build()
    dash.resize(1440, 900)
    dash.show()
    if tour:
        _until(lambda: _step(dash).startswith("Step 1"))
    else:
        QTest.qWait(1200)   # showEvent starts the tour after 600 ms
    return dash, store


def _cards(dash) -> list:
    from ui.widgets.coach_mark import CoachMarkOverlay
    return [c for c in dash.findChildren(CoachMarkOverlay) if c.isVisible()]


def _step(dash) -> str:
    """The title of the card on screen, "" without one."""
    cards = _cards(dash)
    return cards[0].findChildren(QLabel)[0].text() if len(cards) == 1 else ""


def _card(dash) -> tuple[str, str, QPushButton, QPushButton]:
    """(title, body, action button, close button) of the one card on screen."""
    _until(lambda: _cards(dash))        # a page built on a busy PC can take a while
    cards = _cards(dash)
    assert len(cards) == 1, [c.findChildren(QLabel)[0].text() for c in cards]
    title, body = cards[0].findChildren(QLabel)[:2]
    buttons = cards[0].findChildren(QPushButton)   # close, action[, second choice]
    close, action = buttons[0], buttons[1]
    return title.text(), body.text(), action, close


def _second_choice(dash) -> QPushButton:
    """The card's second button (step 5 only)."""
    buttons = _cards(dash)[0].findChildren(QPushButton)
    assert len(buttons) == 3, [b.text() for b in buttons]
    return buttons[2]


def _rail_pages(dash) -> list[str]:
    return [e.label for s in dash._nav_sections for e in s["entries"]]


def _to_last_step(dash) -> None:
    """Run the tour from its first card to step 5."""
    _click(dash, _card(dash)[2], NO_CARD)
    _scan_answers(dash, "Step 2")
    for step in ("Step 3", "Step 4", "Step 5"):
        _click(dash, _card(dash)[2], step)


NO_CARD = ""


def _then(dash, step) -> None:
    """Wait for the card ``step``. For NO_CARD: until the card is gone, and then long enough
    to see that no other one comes."""
    if step == NO_CARD:
        _until(lambda: not _cards(dash))
        QTest.qWait(600)
    else:
        _until(lambda: _step(dash).startswith(step) and _arrived(dash))


def _click(dash, button, step) -> None:
    button.click()
    _then(dash, step)


def _scan_answers(dash, step, n=_base.N) -> None:
    """The scan's answer arrives. ``step``: the card it leads to, or NO_CARD."""
    dash._on_m1_result(_base._scan(n))
    _then(dash, step)
    _until(lambda: _arrived(dash))


def _page(dash) -> str:
    return dash._nav_current_page_label


def test_the_tour_goes_scan_devices_home_whats_wrong() -> None:
    dash, _ = _first_launch()
    title, _body, action, _x = _card(dash)
    assert (title, action.text(), _page(dash)) == (
        "Step 1 of 5 — Scan your network", "Start Scan →", L.HOME)
    _click(dash, action, NO_CARD)
    assert dash._is_scanning and not _cards(dash), "nothing to say while the scan runs"
    _scan_answers(dash, "Step 2")
    title, body, action, _x = _card(dash)
    assert (title, _page(dash)) == ("Step 2 of 5 — Your devices", L.DEVICES)
    assert _menu(dash) == ("Discover", [L.DEVICES])
    _click(dash, action, "Step 3")
    title, _body, action, _x = _card(dash)
    assert (title, _page(dash)) == ("Step 3 of 5 — Your Home page", L.HOME)
    _click(dash, action, "Step 4")
    title, body, action, _x = _card(dash)
    assert (title, action.text(), _page(dash)) == (
        "Step 4 of 5 — What's Wrong?", "Next →", L.HOME)
    assert "What's Wrong?" in dash._home_page._btn_diagnose.text().replace("\u2019", "'")
    _click(dash, action, "Step 5")
    title, _body, action, _x = _card(dash)
    assert (title, action.text(), _second_choice(dash).text()) == (
        "Step 5 of 5 — Your menu", "Keep it simple", "Show everything")
    _click(dash, _second_choice(dash), NO_CARD)
    assert not _cards(dash)
    assert _page(dash) == L.HOME and _menu(dash) == ("Getting Started", [L.HOME])
    # A second launch, and a second scan, say nothing.
    dash._set_scanning(False)
    dash._start_tour()
    _scan_answers(dash, NO_CARD)
    assert not _cards(dash) and _page(dash) == L.HOME
    dash.close()


def test_the_real_scan_button_counts_as_step_one() -> None:
    dash, _ = _first_launch()
    _card(dash)
    _click(dash, dash._header_scan_btn, NO_CARD)
    assert dash._is_scanning and not _cards(dash)
    _scan_answers(dash, "Step 2")
    assert _card(dash)[0].startswith("Step 2")
    dash.close()


def test_closing_the_first_card_ends_the_tour_and_the_scan_still_lands_on_devices() -> None:
    dash, _ = _first_launch()
    _click(dash, _card(dash)[3], NO_CARD)
    assert not _cards(dash)
    _click(dash, dash._home_page._btn_scan, NO_CARD)
    _scan_answers(dash, NO_CARD)
    assert not _cards(dash), "the tour came back after it was closed"
    assert _page(dash) == L.DEVICES
    _go(dash, L.HOME)
    _scan_answers(dash, NO_CARD)
    assert _page(dash) == L.HOME, "only the first scan moves the user"
    dash._start_tour()
    QTest.qWait(300)
    assert not _cards(dash)
    dash.close()


def test_closing_it_halfway_ends_it() -> None:
    dash, _ = _first_launch()
    _click(dash, _card(dash)[2], NO_CARD)
    _scan_answers(dash, "Step 2")
    _click(dash, _card(dash)[3], NO_CARD)
    assert not _cards(dash) and _page(dash) == L.DEVICES
    dash._start_tour()
    QTest.qWait(300)
    assert not _cards(dash)
    dash.close()


def test_opening_another_page_ends_the_tour() -> None:
    dash, _ = _first_launch()
    _click(dash, _card(dash)[2], NO_CARD)
    _go(dash, L.DEVICES)                # looking at the list fill up is fine
    _scan_answers(dash, "Step 2")
    assert _card(dash)[0].startswith("Step 2")
    _go(dash, L.SPEED_TEST)
    _until(lambda: not _cards(dash))    # the page changes after a fade
    assert not _cards(dash), "the card stayed on a page it does not describe"
    dash.close()


def test_a_user_who_went_elsewhere_during_the_scan_is_not_moved() -> None:
    dash, _ = _first_launch()
    _click(dash, _card(dash)[2], NO_CARD)
    _go(dash, L.SPEED_TEST)
    _scan_answers(dash, NO_CARD)
    assert not _cards(dash) and _page(dash) == L.SPEED_TEST
    dash.close()


def test_a_scan_that_ends_while_the_page_fades_does_not_move_the_user() -> None:
    """The tour heard of the page change only when the 80 ms fade-out ended, so devices
    listed during the fade moved the user to Devices. Seen on a slow macOS runner."""
    dash, _ = _first_launch()
    _click(dash, _card(dash)[2], NO_CARD)
    dash._nav_rail_go_to(L.SPEED_TEST)  # the fade has not run: the stack still shows Home
    _scan_answers(dash, NO_CARD)
    assert not _cards(dash) and _page(dash) == L.SPEED_TEST
    dash.close()


def test_the_scan_question_and_a_card_are_never_up_together() -> None:
    seen = []
    dash, _ = _first_launch(confirm=lambda: seen.append(len(_cards(_DASH[0]))) or False)
    _DASH.append(dash)
    _click(dash, _card(dash)[2], NO_CARD)
    assert seen == [0], "a card was on screen behind the question"
    assert not dash._is_scanning and not _cards(dash), "Cancel ends the tour"
    dash.close()


_DASH: list = []


def test_a_scan_that_finds_nothing_or_fails_ends_the_tour() -> None:
    dash, _ = _first_launch()
    _click(dash, _card(dash)[2], NO_CARD)
    dash._on_prescan_error("x")
    _until(lambda: not dash._is_scanning)
    dash._start_full_scan()
    _scan_answers(dash, NO_CARD)
    assert not _cards(dash)
    dash.close()


def test_people_who_finished_an_old_tour_do_not_get_the_new_one() -> None:
    from ui.guided_tour import GuidedTour
    for key in ("ui/onboarding_v2_done", "tour/v1_done", "tour/v2_done"):
        _qs().clear()
        assert not GuidedTour.seen()
        _qs().setValue(key, True)
        assert GuidedTour.seen(), key
    dash, _ = _first_launch(tour=False)
    assert not _cards(dash)
    dash.close()


def test_settings_restarts_the_tour_without_a_new_scan() -> None:
    _qs().setValue("ui/onboarding_v2_done", True)
    dash, _ = _first_launch(tour=False)
    dash._on_m1_result(_base._scan())
    dash._open_settings_dialog()
    _until(lambda: dash._settings_dlg.isVisible())
    texts = [b.text() for b in dash._settings_page.findChildren(QPushButton)]
    assert texts.count("Restart guided tour") == 1
    assert not {"Run first-time setup", "Skip all guided hints"} & set(texts)
    _click(dash, next(b for b in dash._settings_page.findChildren(QPushButton)
                      if b.text() == "Restart guided tour"), "Step 1")
    assert not dash._settings_dlg.isVisible(), "the dialog would cover the tour"
    title, body, action, _x = _card(dash)
    assert title.startswith("Step 1") and action.text() == "Next →"
    _click(dash, action, "Step 2")
    assert not dash._is_scanning
    assert _card(dash)[0].startswith("Step 2") and _page(dash) == L.DEVICES
    dash.close()


def test_every_step_shows_its_whole_text_native() -> None:
    from PyQt6.QtWidgets import QApplication, QWidget
    from ui.guided_tour import _STEPS, _REPLAY_STEP_ONE
    from ui.styles import MAIN_STYLE, get_app_qss
    from ui.widgets.coach_mark import CoachMarkOverlay
    app = QApplication(["netsentinel-test", "-platform", "windows"])
    app.setStyleSheet(MAIN_STYLE + get_app_qss())
    window = QWidget()
    for step in (*_STEPS, _REPLAY_STEP_ONE):
        card = CoachMarkOverlay(window, step.title, step.body, step.action)
        title, body = card.findChildren(QLabel)[:2]
        for label in (title, body):
            label.ensurePolished()
        assert body.heightForWidth(body.width()) <= body.height(), step.title
        assert title.sizeHint().width() <= title.width(), step.title


# ── B4: messages wait for the tour ────────────────────────────────────────────

def _toasts() -> list[str]:
    from ui.widgets.toast import ToastManager, _Toast
    parent = ToastManager.instance()._parent
    return [t.findChildren(QLabel)[1].text() for t in parent.findChildren(_Toast) if t.isVisible()]


def test_messages_wait_until_the_tour_is_closed() -> None:
    from ui.widgets.toast import ToastManager
    dash, _ = _first_launch()
    ToastManager.show("Saved", "success")
    ToastManager.show("The file could not be saved.", "error")
    QTest.qWait(200)
    assert _toasts() == []
    _click(dash, _card(dash)[3], NO_CARD)
    _until(_toasts)
    assert _toasts() == ["The file could not be saved."], "only what still needs the user"
    dash.close()


def test_starting_up_and_scanning_say_nothing() -> None:
    dash, _ = _first_launch()
    _click(dash, _card(dash)[3], NO_CARD)
    QTest.qWait(1500)           # the logger starts by itself 1.5 s after launch
    assert _toasts() == [], "nobody asked for the logger to start"
    dash._start_full_scan()
    _scan_answers(dash, NO_CARD)
    dash._active_count = 1
    dash._on_worker_done()
    from modules.alert_types import AlertFired
    dash._surface_alert_in_app(AlertFired(
        rule_name="T", rule_type="HOST_DOWN", host="10.0.0.1", message="m",
        severity="WARNING", ts=1000))
    QTest.qWait(200)
    assert _toasts() == []
    assert not dash._home_page._alert_scope_card_wanted(), "nothing changed for a new user"
    dash.close()



# ── Simple menu (trust week, session 7): re-orders, never hides ───────────────

def test_keep_it_simple_puts_everyday_first_and_keeps_every_page() -> None:
    from ui.nav import simple_menu
    dash, _ = _first_launch()
    before = sorted(_rail_pages(dash))
    _to_last_step(dash)
    _click(dash, _card(dash)[2], NO_CARD)        # Keep it simple
    assert not _cards(dash)
    assert simple_menu.is_enabled()
    assert dash._nav_sections[0]["name"] == "Everyday"
    assert [e.label for e in dash._nav_sections[0]["entries"]] == list(simple_menu.EVERYDAY_PAGES)
    assert sorted(_rail_pages(dash)) == before, "a page left the menu"
    assert len(_rail_pages(dash)) == len(set(_rail_pages(dash))), "a page is listed twice"
    assert dash._settings_page._chk_simple_menu.isChecked(), "Settings shows the old choice"
    for label in (L.HOME, L.PORT_SCAN_TCP, L.LAB_MODE, L.DEVICES):   # every kind still opens
        _go(dash, label)
        assert _page(dash) == label
    assert _menu(dash)[0] == "Everyday"          # Devices now lives in Everyday
    dash.close()


def test_show_everything_and_closing_the_card_keep_the_full_menu() -> None:
    from ui.nav import simple_menu
    for finish in ("second", "close"):
        _qs().clear()
        dash, _ = _first_launch()
        _to_last_step(dash)
        _click(dash, _second_choice(dash) if finish == "second" else _card(dash)[3], NO_CARD)
        assert not _cards(dash)
        assert not simple_menu.is_enabled(), finish
        assert dash._nav_sections[0]["name"] == "Getting Started", finish
        dash.close()


def test_settings_switches_the_menu_both_ways_and_keeps_the_page() -> None:
    dash, _ = _build()
    _go(dash, L.PORT_SCAN_TCP)
    all_pages = sorted(_rail_pages(dash))
    dash._settings_page._chk_simple_menu.setChecked(True)
    _until(lambda: dash._nav_sections[0]["name"] == "Everyday" and _arrived(dash))
    QTest.qWait(300)            # and the user is not moved afterwards
    assert dash._nav_sections[0]["name"] == "Everyday"
    assert sorted(_rail_pages(dash)) == all_pages
    assert _page(dash) == L.PORT_SCAN_TCP, "turning it on moved the user"
    dash._settings_page._chk_simple_menu.setChecked(False)
    _until(lambda: dash._nav_sections[0]["name"] == "Getting Started" and _arrived(dash))
    assert dash._nav_sections[0]["name"] == "Getting Started"
    assert sorted(_rail_pages(dash)) == all_pages
    dash.close()


_TESTS = {n: f for n, f in globals().items() if n.startswith("test_")}


if __name__ == "__main__":
    try:
        _TESTS[sys.argv[1]]()
    except BaseException:  # noqa: BLE001 — report ANY failure through the exit code
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)
    os._exit(0)
