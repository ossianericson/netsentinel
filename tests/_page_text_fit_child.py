"""Subprocess child for tests/test_page_text_fit.py — every page, as the user first sees it.

A Dashboard cannot be built inside pytest (RULE-TP4-DASH); see tests/_lazy_pages_child.py
for the exit-code contract this file follows.

The offscreen platform has no fonts of its own and measures text in a fallback font that is
half as wide again as Segoe UI, so the app's own font is loaded from the Windows font folder
first: text widths then match the real app to the pixel. On Linux the app brings its font
along (ui/linux_fonts.py).
"""
from __future__ import annotations

import html
import os
import re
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
from tests._wait import arrived, go, until  # noqa: E402

from PyQt6.QtCore import QSettings, Qt  # noqa: E402
from PyQt6.QtGui import QFont, QFontDatabase, QFontInfo, QFontMetrics  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import (  # noqa: E402
    QAbstractButton, QAbstractScrollArea, QApplication, QCheckBox, QComboBox, QGroupBox,
    QLabel, QLineEdit, QRadioButton, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTabBar,
    QTableView, QTableWidget, QWidget,
)

from ui.nav.labels import NavLabel as L  # noqa: E402

FONTS = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
# The default window (ui/app_settings.py) with a menu open: the narrowest page a new user sees.
WIDTH, HEIGHT = 1440, 900

_LONE_AMP = re.compile(r"(?<!&)&(?!&)")
_MID_SENTENCE = re.compile(r"[a-z,—–]\s*\n\s*[a-z]")
# Characters that Windows draws as colour emoji even without U+FE0F.
_EMOJI_BMP = {0x231A, 0x231B, 0x23E9, 0x23EA, 0x23EB, 0x23EC, 0x23F0, 0x23F3, 0x25FD, 0x25FE,
              0x2614, 0x2615, 0x26A1, 0x26AA, 0x26AB, 0x26BD, 0x26BE, 0x26C4, 0x26C5, 0x26D4,
              0x26EA, 0x26F2, 0x26F3, 0x26F5, 0x26FA, 0x26FD, 0x2705, 0x270A, 0x270B, 0x2728,
              0x274C, 0x274E, 0x2753, 0x2754, 0x2755, 0x2757, 0x2795, 0x2796, 0x2797, 0x27B0,
              0x27BF, 0x2B1B, 0x2B1C, 0x2B50, 0x2B55}


def _emoji(text: str) -> str:
    return "".join(sorted({ch for ch in text if ord(ch) >= 0x1F000 or ord(ch) in _EMOJI_BMP}))


_APP: QApplication | None = None


def _build():
    global _APP
    _APP = app = QApplication.instance() or QApplication(["netsentinel-test", "-platform", "offscreen"])
    if sys.platform.startswith("linux"):
        from ui import linux_fonts
        linux_fonts.bring_along(app)
        assert QFontInfo(QFont("Segoe UI")).family() == "Selawik", "Selawik not loaded"
    else:
        for name in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf", "segoeuisl.ttf", "seguisym.ttf"):
            if (FONTS / name).exists():
                QFontDatabase.addApplicationFont(str(FONTS / name))
        assert QFontInfo(QFont("Segoe UI")).family() == "Segoe UI", "Segoe UI not loaded"
        app.setFont(QFont("Segoe UI", 9))   # what Windows gives every Qt app
    # The tour starts 600 ms after the window and opens Home, in the middle of a measurement.
    QSettings("NetSentinel", "NetSentinel").setValue("ui/onboarding_v2_done", True)
    dash, _store = _base._build()
    dash._rebuild_nav_for_mode()
    dash.resize(WIDTH, HEIGHT)
    dash.show()
    QTest.qWait(400)
    if not dash._nav_flyout.is_open:
        dash._nav_rail_toggle("Getting Started")
    until(lambda: arrived(dash) and dash._nav_flyout.is_open)
    return dash


def _plain(tip: str) -> str:
    """A tooltip's text without the markup safe_tooltip() wraps it in."""
    return html.unescape(re.sub(r"<[^>]+>", "", tip)).replace("\u00a0", " ")


def _shown(w: QWidget) -> bool:
    return w.isVisible() and not w.visibleRegion().isEmpty()


def _header_need(view: QTableView, text: str) -> int:
    """Width a header section needs: bold, upper case, 11 px with 8 px padding (global QSS),
    unless the table's own style sets another size or padding."""
    size, pad = 11, 8
    own = re.search(r"QHeaderView::section\s*\{([^}]*)\}",
                    view.styleSheet() + view.horizontalHeader().styleSheet())
    if own:
        m = re.search(r"font-size:\s*(\d+)px", own.group(1))
        size = int(m.group(1)) if m else size
        m = re.search(r"padding:\s*(\d+)px(?:\s+(\d+)px)?", own.group(1))
        pad = int(m.group(2) or m.group(1)) if m else pad
    f = QFont(view.horizontalHeader().font())
    f.setPixelSize(size)
    f.setBold(True)
    f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.5)
    fm = QFontMetrics(f)
    return max(fm.horizontalAdvance(line) for line in text.upper().split("\n")) + 2 * pad + 1


class _Delegate(QStyledItemDelegate):
    """The one that every table has anyway, made here: on Linux Python may not ask Qt's own."""


def _cell_overhead(view: QTableView) -> int:
    """What a cell spends besides its text: the QSS item padding, the delegate's text margin on
    each side and the grid line. Measured from the style, for the first cell."""
    model = view.model()
    if model is None or not model.rowCount():
        return 19
    idx = model.index(0, 0)
    opt = QStyleOptionViewItem()
    delegate = view.itemDelegate()
    if type(delegate) is QStyledItemDelegate:
        delegate = _Delegate(view)
    delegate.initStyleOption(opt, idx)
    opt.rect = view.visualRect(idx)
    if opt.rect.width() <= 0:
        return 19
    text = view.style().subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, view)
    margin = view.style().pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, None, view) + 1
    return opt.rect.width() - text.width() + 2 * margin + 1


def _cell_room(view: QTableView, col: int) -> int:
    """The part of a column the user can see: a column pushed past the view's right edge is cut."""
    return min(view.columnWidth(col), view.viewport().width() - view.columnViewportPosition(col))


def _faults(page: QWidget, chrome: QWidget | None = None, shown=_shown) -> list[str]:
    """Single '&', cut-off text, squashed widgets and colour emoji that the user can see.

    *chrome* adds the window around the page (menu, Tips button) but not the other pages.
    """
    def each(cls):
        yield from page.findChildren(cls)
        if chrome is not None:
            stack = chrome._stack
            yield from (w for w in chrome.findChildren(cls) if not stack.isAncestorOf(w))

    out: list[str] = []
    for b in each(QAbstractButton):
        if not shown(b):
            continue
        t = b.text()
        if _LONE_AMP.search(t):
            out.append(f"'&' hidden: {type(b).__name__} {t!r}")
        if _emoji(t):
            out.append(f"emoji: {type(b).__name__} {t!r}")
        if any(ch.isalpha() for ch in t) and b.sizeHint().width() > b.width() + 3:
            out.append(f"cut: {type(b).__name__} {t!r} needs {b.sizeHint().width()} has {b.width()}")
    for tb in each(QTabBar):
        if shown(tb):
            out += [f"'&' hidden: tab {tb.tabText(i)!r}" for i in range(tb.count())
                    if _LONE_AMP.search(tb.tabText(i))]
            out += [f"emoji: tab {tb.tabText(i)!r}" for i in range(tb.count())
                    if _emoji(tb.tabText(i))]
    for g in each(QGroupBox):
        if shown(g) and _LONE_AMP.search(g.title()):
            out.append(f"'&' hidden: group {g.title()!r}")
    for lbl in page.findChildren(QLabel):
        if shown(lbl) and _emoji(lbl.text()):
            out.append(f"emoji: label {lbl.text()[:60]!r}")
        if (shown(lbl) and lbl.wordWrap() and lbl.text()
                and lbl.height() + 3 < lbl.heightForWidth(lbl.width())):
            out.append(f"cut: wrapped {lbl.text()[:40]!r} {lbl.height()} px of "
                       f"{lbl.heightForWidth(lbl.width())}")
        # A line break in the middle of a sentence, in a label that breaks lines itself: single
        # words stand alone between long lines (2.9.3).
        if (shown(lbl) and lbl.wordWrap() and _MID_SENTENCE.search(lbl.text())
                and any(lbl.fontMetrics().horizontalAdvance(line) > lbl.contentsRect().width()
                        for line in lbl.text().split("\n"))):
            out.append(f"broken lines: {lbl.text()[:40]!r} has {lbl.contentsRect().width()} px")
    for cb in page.findChildren(QComboBox):
        if shown(cb) and cb.currentText():
            need = cb.fontMetrics().horizontalAdvance(cb.currentText()) + 28
            if need > cb.width() + 3:
                out.append(f"cut: combo {cb.currentText()!r} needs {need} has {cb.width()}")
    for view in page.findChildren(QTableView):
        model = view.model()
        if not shown(view) or model is None:
            continue
        for col in range(model.columnCount()):
            text = str(model.headerData(col, Qt.Orientation.Horizontal) or "")
            if not text or view.isColumnHidden(col) or not view.horizontalHeader().isVisible():
                continue
            need = _header_need(view, text)
            if need > _cell_room(view, col) + 3:
                out.append(f"cut: header {text!r} needs {need} has {_cell_room(view, col)}")
        if isinstance(view, QTableWidget):
            fm = view.fontMetrics()
            over = _cell_overhead(view)
            for row in range(min(view.rowCount(), 40)):
                for col in range(view.columnCount()):
                    item = view.item(row, col)
                    if (item is None or view.isColumnHidden(col) or not item.text()
                            or view.cellWidget(row, col) is not None):
                        continue
                    if (fm.horizontalAdvance(item.text()) + over > _cell_room(view, col)
                            and item.text() not in _plain(item.toolTip())):
                        out.append(f"cut: cell {item.text()[:40]!r} has {_cell_room(view, col)} px "
                                   "and no full text on hover")
    # A page wider than the room it gets is clipped at the right edge.
    if not isinstance(page, QAbstractScrollArea) and page.minimumSizeHint().width() > page.width() + 3:
        out.append(f"cut: page needs {page.minimumSizeHint().width()} px wide, has {page.width()}")
    if not isinstance(page, QAbstractScrollArea) and page.minimumSizeHint().height() > page.height() + 3:
        out.append(f"cut: page needs {page.minimumSizeHint().height()} px tall, has {page.height()}")
    for k in page.findChildren(QWidget):
        if (isinstance(k, (QAbstractButton, QLabel, QComboBox, QLineEdit)) and shown(k)
                and not isinstance(k, (QCheckBox, QRadioButton))
                and k.height() + 3 < k.minimumSizeHint().height()):
            text = k.text() if hasattr(k, "text") else ""
            if not text:
                continue
            out.append(f"squashed: {type(k).__name__} {str(text)[:40]!r} "
                       f"{k.height()} px of {k.minimumSizeHint().height()}")
    return out


def _walk(dash, tips: bool) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for label in L:
        go(dash, label)
        QTest.qWait(150)            # and the page has laid itself out
        if tips and dash._tip_bar.isVisible():
            dash._tip_bar.setChecked(True)
            QTest.qWait(150)
        page = dash._stack.currentWidget()
        faults = _faults(page, chrome=dash)
        if faults:      # a page still laying itself out: count only what is still wrong
            QTest.qWait(600)
            faults = sorted(set(faults) & set(_faults(page, chrome=dash)))
        if tips:
            dash._tip_bar.setChecked(False)
        if faults:
            found[str(label)] = sorted(set(faults))
    return found


def _report(found: dict[str, list[str]]) -> str:
    return "\n".join(f"{page}:\n    " + "\n    ".join(f) for page, f in found.items())


def test_every_page_fits_at_the_default_window_size() -> None:
    dash = _build()
    found = _walk(dash, tips=False)
    assert not found, "\n" + _report(found)
    dash.close()


def test_tips_open_only_when_the_user_asks() -> None:
    dash = _build()
    for label in (L.NETWORK_LOGGER, L.LAB_MODE, L.MONITOR_STATUS):   # all opened Tips by themselves
        go(dash, label)
        QTest.qWait(150)            # nothing opens by itself
        assert not dash._tip_bar.isChecked(), label
        assert not dash._help_panel.isVisible(), label
    dash._tip_bar.setChecked(True)          # the user's own click still opens them
    until(lambda: dash._help_panel.isVisible())
    assert dash._help_panel.isVisible()
    dash.close()


def test_the_tips_button_text_shows_in_the_light_theme() -> None:
    from ui import styles as _s
    dash = _build()
    _s.apply_theme("Arctic Clean")
    QTest.qWait(200)
    sheet = dash._tip_bar.styleSheet()
    for state in ("hover", "checked"):
        colour = re.search(rf"QPushButton:{state} \{{ color:(#\w+)", sheet).group(1)
        assert colour.upper() == _s.TEXT_PRIMARY.upper(), (state, colour)   # was white on white
    dash.close()


def test_the_network_map_toolbar_fits() -> None:
    """D4: "Hierarchy" and "Share" were cut off once the map showed devices."""
    from ui.pages.network_map_page import NetworkMapPage
    dash = _build()
    go(dash, L.NETWORK_MAP)
    page = dash.findChild(NetworkMapPage)
    page.render([{"ip": "192.168.1.20", "mac": "aa:bb:cc:dd:ee:01", "hostname": "nas",
                  "risk_level": "CLEAN"}], gateway_ip="192.168.1.1", persist_cache=False)
    page._bw_legend.setVisible(True)        # as with the traffic overlay on, the default
    QTest.qWait(300)
    from PyQt6.QtWidgets import QPushButton
    toolbar = [page._layout_combo, page._bw_legend, *page._map_actions,
               *[b for b in page.findChildren(QPushButton) if b.isVisible() and b.text()]]
    cut = [f"{(w.currentText() if w is page._layout_combo else w.text())[:30]!r} "
           f"{w.width()} of {w.sizeHint().width()}"
           for w in toolbar if w.width() + 3 < w.sizeHint().width()]
    assert not cut, cut
    dash.close()


def test_the_devices_table_shows_short_values_in_full() -> None:
    """D6: "No known issues" read "No known ..." — Verdict was pushed past the table's edge.
    Device types and verdicts are a fixed set of short words: they get room, not a hover."""
    from ui.tabs_helpers import _add_row
    dash = _build()
    go(dash, L.DEVICES)
    t = dash._m1_table
    t.setSortingEnabled(False)      # rows would move while they fill
    dash._m1_stack.setCurrentIndex(1)   # as after a scan
    for dtype in ("Smart Home Hub / Display", "Video Doorbell / Intercom", "Computer / Workstation"):
        _add_row(t, ["192.168.100.100", "ET0021B7A3091A", "aa:bb:cc:dd:ee:ff", "Espressif Inc.",
                     "CLEAN", dtype, "", "", "No known issues"], "CLEAN")
    QTest.qWait(300)
    fm, over = t.fontMetrics(), _cell_overhead(t)
    cut = [f"{t.item(r, c).text()!r} needs {fm.horizontalAdvance(t.item(r, c).text()) + over} "
           f"has {_cell_room(t, c)}"
           for r in range(t.rowCount()) for c in (0, 2, 5, 8) if t.item(r, c) is not None
           if fm.horizontalAdvance(t.item(r, c).text()) + over > _cell_room(t, c)]
    assert not cut, sorted(set(cut))
    dash.close()


def test_a_long_vendor_shows_in_full_on_hover() -> None:
    """Phase 4: the vendor's hover gave where it came from, not the name it cut short. Since
    v2.9.3 the cell shows the short name of the maker, so the hover is where the full one is."""
    dash = _build()
    vendor = "Sony Interactive Entertainment \u2014 PlayStation 4 / PS5"
    dash._m1_populate_device_table({"devices": [{
        "ip": "192.168.1.71", "mac": "78:c8:81:d7:9f:fe", "hostname": "PS5-D79FFE",
        "vendor": vendor, "risk_level": "CLEAN", "device_type": "Games Console",
        "verdict": "No known issues"}]})
    t = dash._m1_table
    cell = next(t.item(r, 3) for r in range(t.rowCount())
                if t.item(r, 0) is not None and t.item(r, 0).text() == "192.168.1.71")
    assert cell.text() == "Sony"
    assert vendor in _plain(cell.toolTip()), _plain(cell.toolTip())
    dash.close()


def test_a_long_adapter_name_shows_in_full_on_hover() -> None:
    """Phase 4: "Bluetooth Network Connection" was cut short on Network Info, nothing on hover."""
    dash = _build()
    name, ssid = "Bluetooth Network Connection 2", "Home-Network-5GHz-Extender"
    info = dict(getattr(dash, "_net_info", None) or {})
    info["adapters"] = [{"name": name, "type": "WiFi", "ipv4": "192.168.1.5", "mac": "aa:bb:cc:dd:ee:01",
                         "speed_mbps": 0, "signal_pct": 80, "ssid": ssid, "connected": True}]
    dash._update_net_info_ui(info)
    t = dash._adapters_table
    for col, text in ((0, name), (6, ssid)):
        assert text in _plain(t.item(0, col).toolTip()), (col, _plain(t.item(0, col).toolTip()))
    dash.close()


def test_settings_fits() -> None:
    dash = _build()
    dash._open_settings_dialog()
    QTest.qWait(600)
    dlg = dash._settings_dlg
    # Settings is one long scroll page: check everything on it, not only what is in view.
    faults = _faults(dlg, shown=lambda w: w.isVisibleTo(dlg))
    assert not faults, "\n" + "\n".join(sorted(set(faults)))
    dlg.close()
    dash.close()


def test_every_page_fits_with_its_tips_open() -> None:
    dash = _build()
    found = _walk(dash, tips=True)
    assert not found, "\n" + _report(found)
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
