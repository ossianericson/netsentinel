"""Phase 4 C4 — the plugin poll outcome must reach the alert engine.

`PluginPollingWorker.error` lands in `HardwareIntegrationPage._on_plugin_error`,
which updates the card's health counter and stops there. INFRA_UNREACHABLE needs
that same observation, plus the matching healthy observation from
`_on_plugin_result` — without the healthy one the EvidenceGate episode never
ends and the device can never be reported as recovered.

The page emits; the Dashboard evaluates. Two halves, tested separately: the page
against a real widget, the handler against a Dashboard double (RULE-TP4-DASH).
"""
from __future__ import annotations

import ast
from pathlib import Path
from unittest.mock import MagicMock

import pytest

try:
    from PyQt6.QtWidgets import QApplication
    from ui.dashboard import Dashboard
    from modules.alert_engine import AlertEngine, AlertRule
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)

_REPO_ROOT = Path(__file__).resolve().parent.parent


# ── The page emits a reachability observation ────────────────────────────────

@pytest.fixture
def page(monkeypatch):
    import ui.pages.hardware_integration_page as mod

    monkeypatch.setattr(mod, "_load_instances", lambda: [])
    monkeypatch.setattr(mod, "_load_paths", lambda: [])
    monkeypatch.setattr(mod, "_load_last_result", lambda _i: None)
    monkeypatch.setattr(mod, "_record_error", lambda i, m: {"consecutive": 1, "disabled": False})
    monkeypatch.setattr(mod, "_record_success", lambda i: {"consecutive": 0})

    p = mod.HardwareIntegrationPage(parent=None)
    seen: list = []
    p.plugin_reachability.connect(lambda *a: seen.append(a))
    p._seen = seen
    yield p
    try:
        p.deleteLater()
    except RuntimeError:
        pass  # non-fatal — already gone
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()


def test_plugin_error_emits_an_unreachable_observation(page):
    page._on_plugin_error("modem-1", "TIMEOUT: no response after 5s")

    assert len(page._seen) == 1, "a failed poll must be reported to the alert engine"
    instance_id, unreachable, _label, reason = page._seen[0]
    assert instance_id == "modem-1"
    assert unreachable is True
    assert "TIMEOUT" in reason


def test_auth_failure_is_not_an_unreachable_observation(page):
    """Wrong credentials mean the device answered — it is not unreachable.

    Mirrors _record_error()'s existing AUTH carve-out; counting it here would
    raise "your modem is not responding" for a mistyped password.
    """
    page._on_plugin_error("modem-1", "AUTH: bad password")

    assert len(page._seen) == 1
    assert page._seen[0][1] is False


def test_successful_poll_emits_a_healthy_observation(page):
    page._on_plugin_result("modem-1", {"status": {}})

    assert len(page._seen) == 1
    assert page._seen[0][1] is False, (
        "the healthy observation is what ends the EvidenceGate episode — without "
        "it a recovered device stays 'down' forever"
    )


def test_error_reported_inside_a_result_payload_counts_as_unreachable(page):
    page._on_plugin_result("modem-1", {"status": {"extra": {"error": "TIMEOUT: gone"}}})

    assert len(page._seen) == 1
    assert page._seen[0][1] is True


def test_a_device_that_answers_something_else_is_not_unreachable(page):
    """The card says "someone else is signed in" and after two checks the alert said "is not
    responding". It answered; ERR: says nothing about whether a device is there."""
    page._on_plugin_result("modem-1", {"status": {"extra": {
        "error": "ERR: The router lets one person in at a time, and someone else is signed in."}}})
    page._on_plugin_error("modem-1", "ERR: list index out of range")

    assert page._seen == []


# ── The Dashboard handler evaluates it ───────────────────────────────────────

def _fake_dashboard(engine):
    fake = MagicMock()
    fake._alert_engine = engine
    fake._alerts_seen = []
    fake._surface_alert_in_app = fake._alerts_seen.append
    fake._store = MagicMock()
    return fake


def test_handler_fires_after_two_consecutive_failures(monkeypatch):
    monkeypatch.setattr("ui.dashboard.has_usable_ipv4_link", lambda: True)  # hermetic
    engine = AlertEngine(rules=[
        AlertRule(name="Infra", rule_type="INFRA_UNREACHABLE", cooldown_s=0, enabled=True)
    ])
    fake = _fake_dashboard(engine)

    Dashboard._on_plugin_reachability(fake, "modem-1", True, "ZTE MC889", "timeout")
    assert fake._alerts_seen == [], "one failed poll is a blip"
    Dashboard._on_plugin_reachability(fake, "modem-1", True, "ZTE MC889", "timeout")

    assert len(fake._alerts_seen) == 1
    assert fake._alerts_seen[0].rule_type == "INFRA_UNREACHABLE"


def test_handler_is_a_no_op_without_an_engine():
    fake = _fake_dashboard(None)
    Dashboard._on_plugin_reachability(fake, "modem-1", True, "ZTE MC889", "timeout")
    assert fake._alerts_seen == []


def test_page_signal_is_connected_to_the_handler():
    """RULE-DW1: the emit is useless unless something is listening."""
    tree = ast.parse((_REPO_ROOT / "ui" / "tabs.py").read_text(encoding="utf-8"))

    wired = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute) and n.func.attr == "connect"
        and isinstance(n.func.value, ast.Attribute)
        and n.func.value.attr == "plugin_reachability"
    ]
    assert len(wired) == 1, (
        "ui/tabs.py must connect HardwareIntegrationPage.plugin_reachability "
        f"exactly once; found {len(wired)}"
    )


# ── Alert-quality pass (2026-12-07) ──────────────────────────────────────────
# Measured: stored INFRA_UNREACHABLE alerts read "8c3cf102de38a8ed is not
# responding (NET: ZTE modem unreachable at 192.168.254.1: HTTPSConnectionPool(...
# [WinError 10051] En socketåtgärd ...)" — the instance id as the name, a raw
# localized exception as the reason (RULE-A2), and fired while this PC itself
# had no network.

def test_label_is_the_instance_name_not_its_id(page, monkeypatch):
    import ui.pages.hardware_integration_page as mod
    monkeypatch.setattr(mod, "_load_instances", lambda: [
        {"id": "8c3cf102de38a8ed", "path": "zte_plugin.py", "name": "ZTE MC889"},
    ])
    page._on_plugin_error("8c3cf102de38a8ed", "NET: unreachable")
    assert page._seen[0][2] == "ZTE MC889"


def test_plugin_file_or_dependency_problem_is_no_reachability_observation(page):
    """A missing plugin file says nothing about whether the device answers."""
    page._on_plugin_error("modem-1", "FILE: plugin file not found at x.py")
    page._on_plugin_error("modem-1", "DEPS: pip install foo")
    assert page._seen == []


def _infra_engine():
    return AlertEngine(rules=[
        AlertRule(name="Infra", rule_type="INFRA_UNREACHABLE", cooldown_s=0, enabled=True)
    ])


_RAW = ("NET: ZTE modem unreachable at 192.168.254.1: HTTPSConnectionPool(host='x', "
        "port=443): Max retries exceeded [WinError 10051] En socketåtgärd")


def test_handler_message_carries_no_raw_exception_text(monkeypatch):
    monkeypatch.setattr("ui.dashboard.has_usable_ipv4_link", lambda: True)
    fake = _fake_dashboard(_infra_engine())
    for _ in range(2):
        Dashboard._on_plugin_reachability(fake, "modem-1", True, "ZTE MC889", _RAW)
    assert len(fake._alerts_seen) == 1
    msg = fake._alerts_seen[0].message
    assert "ZTE MC889" in msg
    for raw in ("HTTPSConnectionPool", "WinError", "NET:", "socket"):
        assert raw not in msg, f"raw exception text leaked into the alert: {raw!r}"


def test_handler_does_not_blame_the_device_when_this_pc_is_offline(monkeypatch):
    monkeypatch.setattr("ui.dashboard.has_usable_ipv4_link", lambda: False)
    fake = _fake_dashboard(_infra_engine())
    for _ in range(4):
        Dashboard._on_plugin_reachability(fake, "modem-1", True, "ZTE MC889", _RAW)
    assert fake._alerts_seen == []


# ── The device's own page says it too ─────────────────────────────────────────

def test_a_failed_check_shows_on_the_devices_own_page(page, monkeypatch):
    """Without its password the ZTE page went on showing yesterday's signal with no word about it,
    and a Test that failed this way left its button at "Testing…"."""
    import ui.pages.hardware_integration_page as mod
    from ui.pages.plugin_device_page import PluginDevicePage

    path = "/fake/zte_plugin.py"
    monkeypatch.setattr(mod, "_load_instances", lambda: [{"id": "modem-1", "path": path, "name": "ZTE"}])
    device = PluginDevicePage(path, "ZTE", "modem")
    other = PluginDevicePage("/fake/deco_plugin.py", "Deco", "router")
    try:
        stub = MagicMock(_plugin_pages={path: device, "/fake/deco_plugin.py": other})
        page.plugin_failed.connect(lambda p, text: Dashboard._on_plugin_failed(stub, p, text))
        device._testing = True
        device._cred_test_btn.setEnabled(False)

        page._on_plugin_error("modem-1", "No saved password found for ZTE modem at 192.168.254.1.")

        assert not device._banner_frame.isHidden() and device._banner_lbl.text()
        assert device._content_stack.currentIndex() == 1, "the empty state would hide the banner"
        assert device._cred_test_btn.isEnabled()
        assert other._banner_frame.isHidden()

        monkeypatch.setattr(mod, "_record_error", lambda i, m: {"consecutive": 10, "disabled": True})
        page._on_plugin_error("modem-1", "NET: no route")
        assert "Re-enable" in device._banner_lbl.text()
    finally:
        device.deleteLater()
        other.deleteLater()


def test_the_dashboard_listens_for_failed_checks():
    assert "plugin_failed.connect(self._on_plugin_failed)" in (
        _REPO_ROOT / "ui" / "tabs.py").read_text(encoding="utf-8")
