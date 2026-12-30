"""ui/npcap_banner.py: what a page says while this PC does not let it listen to the network."""
from __future__ import annotations

import re

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QApplication, QVBoxLayout, QWidget  # noqa: E402

from modules import net_helper as nh  # noqa: E402
from ui import npcap_banner as m  # noqa: E402
from ui import worker_error_catalogue as WE  # noqa: E402
from ui.error_display import worker_error_text  # noqa: E402
from tests.test_worker_error_catalogue import MAX_VISIBLE_CHARS  # noqa: E402

LINUX = ["no_rights", nh.ASK_PASSWORD, nh.CONNECT_SNAP, nh.JOIN_GROUP, nh.OUTDATED, nh.STARTING, nh.MISSING]


@pytest.fixture
def pc(monkeypatch):
    """This PC as `system`, with `missing` between the app and the network adapter."""
    from types import SimpleNamespace

    def be(system, missing="", driver=True, store=False):
        monkeypatch.setattr(m, "platform", SimpleNamespace(system=lambda: system))
        monkeypatch.setattr(m.capture, "missing", lambda: missing)
        monkeypatch.setattr(m, "is_npcap_available", lambda: driver)
        monkeypatch.setattr(m, "is_store_app", lambda: store)
        monkeypatch.setattr(m.getpass, "getuser", lambda: "ann")
    return be


@pytest.fixture
def bar(qt_app):
    pages: list = []

    def make():
        page = QWidget()
        lay = QVBoxLayout(page)
        banner = m.NpcapMissingBanner(parent=page)
        lay.addWidget(banner)
        page.show()
        pages.append(page)
        return banner
    yield make
    for page in pages:
        page.deleteLater()
    for _ in range(3):
        qt_app.processEvents()


def _said(banner):
    return (banner._msg.text(), banner._btn.text() if not banner._btn.isHidden() else "") if banner.isVisible() else None


# ── Windows and macOS: as before ──────────────────────────────────────────────

@pytest.mark.parametrize("system, driver, store, said", [
    ("Windows", True, False, None),
    ("Windows", False, False, ("Npcap is required for packet capture.", "Download Npcap →")),
    ("Windows", False, True, ("Npcap must be installed manually — Windows Store apps cannot install system drivers.", "Get Npcap at npcap.com →")),
    ("Darwin", True, False, None),
    ("Darwin", False, False, ("libpcap is required.  Install via: brew install libpcap", "View download →")),
])
def test_windows_and_mac_speak_of_the_driver_only(pc, bar, monkeypatch, system, driver, store, said):
    opened: list = []
    monkeypatch.setattr(m.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    pc(system, missing="no_rights", driver=driver, store=store)
    banner = bar()
    assert _said(banner) == said and banner.height() == 28
    banner._btn.click()
    assert opened == ["https://npcap.com/#download"]


@pytest.mark.parametrize("driver, elevated, words", [(False, False, "npcap.com"), (True, False, "Run as administrator"), (True, True, "network adapter")])
def test_windows_words_for_the_page(pc, driver, elevated, words):
    pc("Windows", driver=driver)
    assert words in m.what_capture_needs(elevated)


# ── Linux ─────────────────────────────────────────────────────────────────────

def test_linux_shows_nothing_when_it_may_listen(pc, bar):
    pc("Linux")
    assert _said(bar()) is None


@pytest.mark.parametrize("missing, words, button", [
    ("no_rights", "with root rights", ""), (nh.ASK_PASSWORD, "administrator's password", "Allow listening"),
    (nh.CONNECT_SNAP, "sudo snap connect netsentinel:network-control", "Copy command"),
    (nh.JOIN_GROUP, "sudo usermod -aG netsentinel ann", "Copy command"),
    (nh.OUTDATED, "Use ⚙ › Quit, then start it again", ""), (nh.MISSING, "Restart the PC", "")])
def test_linux_names_the_one_next_step(pc, bar, missing, words, button):
    pc("Linux", missing)
    line, shown = _said(bar())
    assert words in line and shown == button
    assert "npcap" not in line.lower() and "libpcap" not in line.lower()


def test_in_a_snap_the_group_has_to_be_made_first(pc, bar, monkeypatch):
    """The .deb makes it. A snap may not, so the command failed: "group 'netsentinel' does not exist"."""
    pc("Linux", nh.JOIN_GROUP)
    monkeypatch.setattr(m, "snap", lambda: "/snap/netsentinel/1")
    line, button = _said(bar())
    assert "sudo groupadd -f netsentinel && sudo usermod -aG netsentinel ann" in line and button == "Copy command"
    assert len(line) < 120, "it has to fit beside the button in a small window"


@pytest.mark.parametrize("missing", LINUX)
def test_a_command_is_copied_as_it_stands(pc, bar, monkeypatch, missing):
    pc("Linux", missing)
    monkeypatch.setattr(m.NpcapMissingBanner, "_allow", lambda self: None)
    banner = bar()
    QApplication.clipboard().setText("nothing")
    banner._btn.click()
    copied = QApplication.clipboard().text()
    if banner._command:
        assert copied == banner._command and copied in banner._msg.text() and banner._btn.text() == "Copied"
    else:
        assert copied == "nothing"


def test_building_a_page_never_asks_for_a_password(pc, bar, monkeypatch):
    """Only the click may open that window (RULE-UX8)."""
    monkeypatch.setattr(m.net_helper, "connect", lambda: pytest.fail("nobody clicked"))
    pc("Linux", nh.ASK_PASSWORD)
    bar()


def test_after_the_password_every_page_is_free(pc, bar, qt_app, monkeypatch):
    pc("Linux", nh.ASK_PASSWORD)
    here, there = bar(), bar()

    def connect():
        pc("Linux")
        nh._tell(nh.READY)
        return nh.READY
    monkeypatch.setattr(m.net_helper, "connect", connect)
    here._btn.click()
    assert here._worker.wait(3000)
    for _ in range(5):
        qt_app.processEvents()
    assert _said(here) is None and _said(there) is None
    pc("Linux", nh.ASK_PASSWORD)            # the helper was ended from outside
    nh._tell(nh.ASK_PASSWORD)
    qt_app.processEvents()
    assert _said(here)[1] == _said(there)[1] == "Allow listening"


def test_a_window_that_was_closed_can_be_opened_again(pc, bar, qt_app, monkeypatch):
    pc("Linux", nh.ASK_PASSWORD)
    banner = bar()
    monkeypatch.setattr(m.net_helper, "connect", lambda: nh._tell(nh.ASK_PASSWORD) or nh.ASK_PASSWORD)
    banner._btn.click()
    assert "Type an administrator's password" in banner._msg.text() and not banner._btn.isEnabled()
    assert banner._worker.wait(3000)
    for _ in range(5):
        qt_app.processEvents()
    assert _said(banner)[1] == "Allow listening" and banner._btn.isEnabled()


# ── The words elsewhere on the page ───────────────────────────────────────────

LISTENING = [WE.STP, WE.BROADCAST_STORM, WE.ARP_WATCH, WE.DHCP_WATCH, WE.BANDWIDTH, WE.TRAFFIC_OVERLAY, WE.LIVE_PROTOCOL, WE.APP_TRAFFIC]


@pytest.mark.parametrize("spec", LISTENING, ids=lambda s: s.key)
def test_a_failed_check_says_on_linux_what_is_missing_there(pc, spec):
    pc("Windows")
    assert "Npcap" in worker_error_text(spec) and "administrator" in worker_error_text(spec)
    for missing in LINUX:
        pc("Linux", missing)
        text = worker_error_text(spec, "Packet capture did not start: Operation not permitted")
        assert text.startswith(f"⚠ {spec.what}. ") and "Npcap" not in text and "not permitted" not in text
        assert m.what_capture_needs(False) in text and len(text) <= MAX_VISIBLE_CHARS
    pc("Linux")
    assert "is connected" in worker_error_text(spec) and len(worker_error_text(spec)) <= MAX_VISIBLE_CHARS


@pytest.mark.parametrize("spec", [WE.PORT_SCAN_TCP, WE.PORT_SCAN_UDP, WE.IOT_LEARN_RUN, WE.IOT_MONITOR_RUN], ids=lambda s: s.key)
def test_nothing_on_linux_asks_for_a_windows_driver(pc, spec):
    pc("Windows")
    assert "Npcap" in worker_error_text(spec)
    pc("Linux", "no_rights")
    assert "Npcap" not in worker_error_text(spec) and len(worker_error_text(spec)) <= MAX_VISIBLE_CHARS


# ── Marks and pages of which only a part listens ──────────────────────────────

@pytest.mark.parametrize("system, admin_page, listens, elevated, mark", [
    ("Windows", True, False, False, "admin"), ("Windows", True, False, True, ""),
    ("Windows", True, True, False, "admin"), ("Windows", False, True, False, "Npcap"),
    ("Windows", False, True, True, "Npcap"), ("Windows", False, False, False, ""),
    ("Linux", True, False, False, ""), ("Linux", True, True, False, "admin"),
    ("Linux", False, True, False, "admin"), ("Linux", False, True, True, "")])
def test_the_mark_beside_a_page(pc, system, admin_page, listens, elevated, mark):
    pc(system)
    assert m.nav_mark(admin_page, listens, elevated) == mark


@pytest.mark.parametrize("system", ["Windows", "Linux"])
def test_the_dashboard_and_the_help_send_nobody_to_sudo(pc, qt_app, system):
    """On Linux each of the scans runs for every account, and the pages that listen say at the top what to do."""
    from types import SimpleNamespace

    from PyQt6.QtWidgets import QLabel, QTableWidget

    from ui.help_tab import build_help_tab
    from ui.widgets.overview_tile import _SecurityScanPanel
    pc(system)
    panel, page = _SecurityScanPanel(), build_help_tab(SimpleNamespace(
        _open_settings_dialog=lambda: None, _check_for_updates=lambda: None))
    said = [label.text() for label in panel.findChildren(QLabel) + page.findChildren(QLabel) if not label.isHidden()]
    said += [table.item(r, c).text() for table in page.findChildren(QTableWidget)
             for r in range(table.rowCount()) for c in range(table.columnCount()) if table.item(r, c)]
    rights = [text for text in said if re.search("(?i)administrator|(?<!no )admin (required|rights)", text)]
    assert bool(rights) is (system == "Windows"), rights
    for made in (panel, page):
        made.deleteLater()
    qt_app.processEvents()


def test_a_feature_that_only_asks_needs_nothing_on_linux(pc, monkeypatch):
    from ui.pages import discover_page as guide
    monkeypatch.setattr(guide, "has_rights", lambda: m.capture.missing() == "")
    pc("Windows")
    assert guide._requires_here("Npcap + Admin")[0] == "Npcap + Admin" and guide._requires_here("") == ("", "")
    pc("Linux", "no_rights")
    assert guide._requires_here("admin") == ("", "")
    mark, why = guide._requires_here("Npcap")
    assert mark == "admin" and "root" in why and "npcap" not in why.lower()
    pc("Linux")
    assert guide._requires_here("Npcap + Admin") == ("", "")


@pytest.mark.parametrize("system, missing, shown", [
    ("Windows", "no_driver", False), ("Darwin", "no_driver", False), ("Linux", "", False), ("Linux", "no_rights", False),
    ("Linux", nh.MISSING, False), ("Linux", nh.ASK_PASSWORD, True), ("Linux", nh.CONNECT_SNAP, True)])
def test_a_page_that_works_without_it_shows_the_bar_only_for_one_step(pc, qt_app, system, missing, shown):
    pc(system, missing, driver=False)
    page = QWidget()
    banner = m.NpcapMissingBanner(page, optional=True)
    page.show()
    assert banner.isVisible() is shown
    page.deleteLater()
    qt_app.processEvents()


def test_in_a_snap_the_window_says_it_for_all_pages(pc, bar, qt_app):
    """Without that command it may not even ping, and nearly every page does. So the line stands above all of them, once,
    and goes as soon as the command was typed."""
    from ui import linux_notices
    pc("Linux", nh.CONNECT_SNAP)
    earlier = bar()
    window = QWidget()
    window._content_area_layout = QVBoxLayout(window)
    top = linux_notices.one_command_for_the_snap(window)
    window.resize(1400, 60)
    window.show()
    line, button = _said(top)
    assert len(line) <= 100, "in a window of 1024 pixels its end, which is the command, was cut off"
    assert top._btn.x() - top._msg.geometry().right() < 30, "on the first start the tour's first card hid the button"
    assert "ping" in line and "sudo snap connect netsentinel:network-control" in line and button == "Copy command"
    assert window._content_area_layout.itemAt(0).widget() is top
    assert _said(earlier) is None and _said(bar()) is None, "one line is enough, on a page that was there before too"
    top._btn.click()
    assert QApplication.clipboard().text() == "sudo snap connect netsentinel:network-control"
    pc("Linux")
    m.changes().changed.emit()
    assert _said(top) is None
    pc("Linux", nh.OUTDATED)
    m.changes().changed.emit()
    assert _said(top) is None and _said(bar()) is not None, "that is for the page"
    window.deleteLater()
    qt_app.processEvents()


@pytest.mark.parametrize("page_of", ["network_map_page:NetworkMapPage", "app_traffic_page:AppTrafficPage", "protocol_viz_page:ProtocolVizPage"])
def test_these_pages_say_at_the_top_and_have_the_button(pc, qt_app, monkeypatch, page_of):
    """Their error text says: at the top of this page."""
    import importlib
    pc("Linux", nh.ASK_PASSWORD)
    monkeypatch.setattr("ui.pages.protocol_viz_page.QSettings", lambda *a: type("Q", (), {"value": lambda *a, **k: True})())
    file, name = page_of.split(":")
    page = getattr(importlib.import_module(f"ui.pages.{file}"), name)()
    banner = page.findChild(m.NpcapMissingBanner)
    assert banner is not None and banner._btn.text() == "Allow listening" and not banner.isHidden()
    page.deleteLater()
    for _ in range(3):
        qt_app.processEvents()


def test_live_mode_says_what_is_missing_and_stays_off(pc, qt_app, monkeypatch):
    from ui.pages import protocol_viz_page as page_module
    pc("Linux", nh.ASK_PASSWORD)
    monkeypatch.setattr(page_module.sys, "platform", "linux")
    monkeypatch.setattr(page_module, "missing", lambda: nh.ASK_PASSWORD)
    page = page_module.ProtocolVizPage()
    page._toggle_live()
    assert not page._is_live() and page._live_worker is None and not page._btn_live.isChecked()
    assert "Allow listening" in page._canvas_subtitle.text() and "Live capture could not start" in page._canvas_subtitle.text()
    page.deleteLater()
    for _ in range(3):
        qt_app.processEvents()
