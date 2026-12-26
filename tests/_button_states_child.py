"""Subprocess child for tests/test_button_states_golden.py: every button of every page.

A Dashboard cannot be built inside pytest (RULE-TP4-DASH); see tests/_lazy_pages_child.py
for the exit-code contract this file follows.
"""
from __future__ import annotations

import os
import sys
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
from tests._small_window import load_a_font  # noqa: E402
from tests._wait import go, until  # noqa: E402

from PyQt6.QtCore import QSettings  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QPushButton, QToolButton, QWidget  # noqa: E402

from ui.nav.labels import NavLabel as L  # noqa: E402

# 768 px of a laptop without the taskbar, and a Full HD laptop at 150 %.
LARGE, SMALL = (1366, 728), (1280, 672)
# Something runs there from the first minute: the ping check, and the connection log.
_RUNNING = {L.HOME, L.NETWORK_LOGGER}
# The one big button of a page, the tiles of What's Wrong?, a list to choose from, a heading.
_TALL = {"Scan Network", "Rescan", "Run Diagnosis", "Security Scan"}
_TALL_PAGES = {L.PROTOCOL_VISUALIZER}
# The page's own start button, which waits while the start panel offers the same.
_TWICE = {
    L.APP_TRAFFIC: "Start Monitoring",
    L.BANDWIDTH_USAGE: "Start Bandwidth Monitor",
    L.ARP_SPOOF_WATCH: "Start ARP Monitor (30s)",
    L.MONITOR_802_11: "Start Capture",
    L.DHCP_LEASES: "Refresh",
    L.CONFIG_SNAPSHOTS: "Take Snapshot",
}


def _window():
    _base._APP = QApplication.instance() or QApplication(["netsentinel-test", "-platform", "offscreen"])
    load_a_font()
    QSettings("NetSentinel", "NetSentinel").setValue("ui/onboarding_v2_done", True)
    dash, _store = _base._build()
    dash._rebuild_nav_for_mode()
    dash.resize(*LARGE)
    dash.show()
    until(lambda: not dash._lazy_hosts)
    QTest.qWait(1000)
    until(lambda: not dash._lazy_hosts)
    assert not dash._lazy_hosts, sorted(map(str, dash._lazy_hosts))
    return dash


def _plain(button) -> str:
    """The words of a button, without the symbol before them."""
    text = " ".join(button.text().replace("&&", "&").split())
    return text.lstrip("▶■⏹▾▸◆↺↻⟳＋✏⊕⬡⬇ ")


def _buttons(page: QWidget) -> list:
    return [b for kind in (QPushButton, QToolButton) for b in page.findChildren(kind) if b.text().strip()]


def _looks_the_same_when_off(button) -> bool:
    if not button.isVisible():          # has no size and no style yet: ask its sheet
        return bool(button.styleSheet()) and ":disabled" not in button.styleSheet()
    was = button.isEnabled()
    button.blockSignals(True)
    pictures = []
    for on in (True, False):
        button.setEnabled(on)
        pictures.append(button.grab().toImage())
    button.setEnabled(was)
    button.blockSignals(False)
    return pictures[0] == pictures[1]


def _whole(widget) -> bool:
    seen = widget.visibleRegion().boundingRect()
    return seen.height() >= widget.height() - 1 and seen.width() >= widget.width() - 1


def _panels(page) -> list:
    """[(start panel on show, its button)]."""
    from ui.widgets.empty_state_card import EmptyStateCard
    cards = page.findChildren(EmptyStateCard) + page.findChildren(QWidget, "startPanel")
    return [(c, b) for c in cards if c.isVisible() for b in c.findChildren(QPushButton)]


def test_every_button_of_every_page() -> None:
    dash = _window()
    faults: dict[str, list] = {
        "looks the same switched off": [], "Stop is on, and nothing runs": [], "higher than its neighbours": [],
        "two start buttons for one thing": [], "start button not on the screen": []}
    seen = 0
    if _looks_the_same_when_off(dash._header_scan_btn):         # off while a scan runs
        faults["looks the same switched off"].append("the header: Scan")
    for label in [str(k) for k in dash._nav_label_to_widget]:
        go(dash, label)
        QTest.qWait(60)
        page = dash._stack.currentWidget()
        for b in _buttons(page):
            seen += 1
            name = f"{label}: {_plain(b) or b.text()}"
            if _looks_the_same_when_off(b):
                faults["looks the same switched off"].append(name)
            if not b.isVisible():
                continue
            if _plain(b).startswith("Stop") and b.isEnabled() and label not in _RUNNING:
                faults["Stop is on, and nothing runs"].append(name)
            if b.height() > 34 and "\n" not in b.text() and _plain(b) not in _TALL and label not in _TALL_PAGES:
                faults["higher than its neighbours"].append(f"{name} ({b.height()})")
            if _plain(b) == _TWICE.get(label) and _panels(page) and b not in [p for _c, p in _panels(page)]:
                faults["two start buttons for one thing"].append(name)
    for size in (LARGE, SMALL):
        dash.resize(*size)
        QTest.qWait(300)
        go(dash, L.SPEED_TEST)
        run = [b for b in _buttons(dash._stack.currentWidget()) if b.isVisible() and _plain(b) == "Run Speed Test"]
        if not run or not all(map(_whole, run)):
            faults["start button not on the screen"].append(f"{size[0]}x{size[1]} {L.SPEED_TEST}")
        for label in [str(k) for k in dash._nav_label_to_widget]:
            go(dash, label)
            QTest.qWait(60)
            for _card, b in _panels(dash._stack.currentWidget()):
                if not _whole(b):
                    faults["start button not on the screen"].append(f"{size[0]}x{size[1]} {label}: {_plain(b)}")
    print(seen, "buttons")
    for what, where in faults.items():
        print(f"== {what}: {len(where)}")
        for line in where:
            print("  ", line)
    assert seen > 350, seen
    assert not any(faults.values()), {k: len(v) for k, v in faults.items() if v}
    dash.close()


_TESTS = {n: f for n, f in globals().items() if n.startswith("test_")}


if __name__ == "__main__":
    try:
        _TESTS[sys.argv[1]]()
    except BaseException:  # noqa: BLE001 — report ANY failure through the exit code
        traceback.print_exc()
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(1)
    os._exit(0)
