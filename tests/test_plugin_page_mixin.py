"""
Regression tests for ui/plugin_page_mixin.py::_PluginPageMixin._check_hw_autodetect.

RULE-NET1: get_network_info() (modules/utils_net.py) initializes both "gateway"
and "gateway_mac" to None and only overwrites them on successful resolution --
a legitimate runtime state (VPN, flushed ARP cache, DHCP not yet leased), not a
bug. `_net_info.get(key, "")` still returns None when the key is present with an
explicit None value, so the original `.strip()` chained directly on the .get()
result raised AttributeError the moment gateway/gateway_mac hadn't resolved yet
-- the same bug shape that crashed ui/scan_enrichment.py in a live wild-chaos
monkey run (2026-07-21), see tests/test_scan_enrichment.py::
test_plugin_enrichment_handles_unresolved_gateway_mac.

Also covers RULE-PL3: adding or removing a plugin instance must refresh the
Extend flyout in the same handler. The flyout here is the real _FlyoutPanel, so
the assertions read the items it actually rendered rather than a record of the
call -- _reload_section() swallows every exception, so a broken reload would
otherwise pass silently.
"""
import pytest
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QApplication, QStackedWidget, QWidget

from ui.nav.rail import _FlyoutPanel, _NavEntry
from ui.plugin_page_mixin import _PluginPageMixin


class _Stub(_PluginPageMixin):
    def __init__(self, net_info):
        self._net_info = net_info


def test_check_hw_autodetect_handles_unresolved_gateway_and_mac():
    """Both gateway and gateway_mac are None (fresh boot / not yet resolved) --
    must return cleanly instead of raising AttributeError on .strip()."""
    stub = _Stub({"gateway": None, "gateway_mac": None})
    stub._check_hw_autodetect()  # must not raise
    assert getattr(stub, "_hw_detect_last_gw", None) is None, \
        "gw_ip was falsy -- autodetect must bail out before touching the worker"


def test_check_hw_autodetect_handles_resolved_gateway_unresolved_mac(monkeypatch):
    """gateway resolved but gateway_mac still None (route known, ARP not yet
    resolved) -- the exact live-crash scenario. Must not raise on the
    gw_mac = ...strip() line, and must pass gateway_mac=None (not the string
    "None") on to the worker once gw_ip is truthy and detection proceeds.

    HwDetectWorker is a real QThread -- swap in a lightweight fake so this
    test exercises the None-guard without spinning a background thread.
    """
    class _FakeSignal:
        def connect(self, *_a, **_kw):
            pass

    class _FakeWorker:
        def __init__(self, ip, gateway_mac, parent=None):
            self.ip = ip
            self.gateway_mac = gateway_mac
            self.detected = _FakeSignal()
            self.error = _FakeSignal()

        def isRunning(self):
            return False

        def start(self):
            pass

    monkeypatch.setattr("workers.hw_detect_worker.HwDetectWorker", _FakeWorker)

    stub = _Stub({"gateway": "192.168.1.1", "gateway_mac": None})
    stub._check_hw_autodetect()  # must not raise on the gw_mac = ...strip() line

    assert stub._hw_detect_worker.gateway_mac is None


# ── RULE-PL3: plugin add/remove refreshes the Extend flyout ──────────────────

_PLUGIN_LABEL = "Test Router"


class _FakePluginPage(QWidget):
    """Stands in for PluginDevicePage: same constructor and signals, no polling."""
    test_requested = pyqtSignal(str)
    navigate_to = pyqtSignal(str)

    def __init__(self, path, label, hw_type, hw_ip="", credential_label="Password",
                 parent=None):
        super().__init__(parent)
        self._label = label
        self._hw_ip = hw_ip

    def mark_unavailable(self):
        pass  # the stub page has no status display to update


class _FakeLogHub:
    def update_plugin_sources(self, labels):
        self.labels = list(labels)


class _NavHost(_PluginPageMixin):
    """The nav state _on_plugin_page_added/_removed read, without a Dashboard
    (RULE-TP4-DASH). The flyout and stack are real widgets."""

    def __init__(self):
        self._plugin_pages = {}
        self._stack = QStackedWidget()
        self._nav_flyout = _FlyoutPanel()
        self._nav_label_to_widget = {}
        self._nav_page_to_section = {}
        self._nav_pinned_labels = set()
        self._nav_current_page_label = ""
        self._nav_open_section = ""
        self._flyout_dots = {}
        self._log_hub_page = _FakeLogHub()
        self._nav_sections = [
            {"name": "Monitor", "entries": [
                _NavEntry(label="Network Logger", page=None,
                          admin_required=False, audit_item=False, pinned=False)]},
            {"name": "Extend", "entries": [
                _NavEntry(label="Hardware", page=None,
                          admin_required=False, audit_item=False, pinned=False)]},
        ]
        self.went_to = []

    def _refresh_hardware_badge(self):
        pass  # badge widget not part of this host

    def _nav_rail_go_to(self, label):
        self.went_to.append(label)

    def _on_plugin_page_test(self, *_a):
        pass  # live-test path is not exercised here

    def _on_rail_pin_toggle(self, *_a):
        pass  # pinning is not exercised here

    def _on_rail_pin_move(self, *_a):
        pass  # pinning is not exercised here

    def flyout_labels(self):
        return list(self._nav_flyout._items)

    def dispose(self):
        for w in (self._nav_flyout, self._stack):
            try:
                w.deleteLater()
            except RuntimeError:
                pass  # already deleted by Qt
        app = QApplication.instance()
        if app:
            for _ in range(3):
                app.processEvents()


@pytest.fixture
def nav_host(monkeypatch, tmp_path):
    monkeypatch.setattr("ui.pages.plugin_device_page.PluginDevicePage", _FakePluginPage)
    monkeypatch.setattr(
        "ui.pages.hardware_integration_page._validate_script",
        lambda _p: (True, "", {"type": "router", "ip": "192.168.1.1"}),
    )
    script = tmp_path / "test_router.py"
    script.write_text("# stub plugin\n", encoding="utf-8")
    host = _NavHost()
    yield host, str(script)
    host.dispose()


def _open_section(host, name):
    host._reload_section(name, force_open=True)
    assert host._nav_open_section == name


def test_adding_a_plugin_shows_it_in_the_extend_flyout_immediately(nav_host):
    """RULE-PL3 add path: the new item is in the rendered flyout as soon as the
    handler returns -- no close-and-reopen needed."""
    host, path = nav_host
    _open_section(host, "Monitor")          # user is looking at a different section

    host._on_plugin_page_added(path, _PLUGIN_LABEL)

    assert host._nav_open_section == "Extend"
    assert host.flyout_labels() == ["Hardware", _PLUGIN_LABEL]
    assert host.went_to == [_PLUGIN_LABEL]


def test_the_new_page_belongs_to_the_address_that_was_entered(nav_host, monkeypatch):
    """It showed the plugin's own address, the usual one of this maker, until the next start. A password
    saved there was saved for a router that nobody has."""
    from ui.widgets import hub_helpers
    host, path = nav_host
    monkeypatch.setattr(hub_helpers, "_load_instances", lambda: [
        {"id": "mine", "path": path, "ip": "192.168.50.7"}, {"id": "cabin", "path": path, "ip": "10.0.0.1"}])

    host._on_plugin_page_added(path, _PLUGIN_LABEL)

    assert host._plugin_pages[path]._hw_ip == "192.168.50.7"
    assert hub_helpers._instance_of(path, "10.0.0.1")["id"] == "cabin"


def test_removing_a_plugin_while_extend_is_open_drops_it_immediately(nav_host):
    """RULE-PL3 remove path: with Extend on screen, the removed item disappears
    from the rendered flyout in the same handler."""
    host, path = nav_host
    host._on_plugin_page_added(path, _PLUGIN_LABEL)
    assert _PLUGIN_LABEL in host.flyout_labels()

    host._on_plugin_page_removed(path)

    assert host.flyout_labels() == ["Hardware"]
    assert _PLUGIN_LABEL not in host._nav_label_to_widget


def test_removing_a_plugin_while_another_section_is_open_leaves_that_section(nav_host):
    """With a different section open, removal must not hijack the flyout to
    Extend -- and Extend must no longer list the item the next time it opens."""
    host, path = nav_host
    host._on_plugin_page_added(path, _PLUGIN_LABEL)
    _open_section(host, "Monitor")

    host._on_plugin_page_removed(path)

    assert host._nav_open_section == "Monitor"
    assert host.flyout_labels() == ["Network Logger"]
    _open_section(host, "Extend")
    assert host.flyout_labels() == ["Hardware"]
