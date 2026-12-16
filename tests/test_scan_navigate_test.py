"""Tests for tools/scan_navigate_test.py — import, whitelist safety, CLI wiring.

Run locally only:
    python -m pytest -m monkey

Never runs in CI (excluded by addopts in pyproject.toml).
"""
import importlib
import logging
import sys
import subprocess
from pathlib import Path

import pytest

TOOLS_ROOT = Path(__file__).parent.parent / "tools"

pytestmark = pytest.mark.monkey


def _import_scan_navigate():
    """Import scan_navigate_test without executing main()."""
    if "scan_navigate_test" in sys.modules:
        return sys.modules["scan_navigate_test"]
    spec = importlib.util.spec_from_file_location(
        "scan_navigate_test", TOOLS_ROOT / "scan_navigate_test.py"
    )
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except ImportError as exc:
        pytest.skip(f"scan_navigate_test dependency missing: {exc}")
    sys.modules["scan_navigate_test"] = mod
    return mod


def test_import():
    mod = _import_scan_navigate()
    assert hasattr(mod, "ScanNavigateTester")
    assert hasattr(mod, "ScanNavConfig")


def test_subclasses_monkey_tester():
    mod = _import_scan_navigate()
    assert issubclass(mod.ScanNavigateTester, mod._mt.MonkeyTester)


def test_scan_targets_well_formed():
    mod = _import_scan_navigate()
    assert len(mod._SCAN_TARGETS) >= 5
    for target in mod._SCAN_TARGETS:
        assert isinstance(target["page"], str) and target["page"]
        assert isinstance(target["buttons"], list) and target["buttons"]
        for label in target["buttons"]:
            assert isinstance(label, str) and label
        if "prefill" in target:
            assert isinstance(target["prefill"], str) and target["prefill"]


def test_syn_and_udp_scan_targets_have_prefill():
    """_start_syn_scan()/_start_udp_scan() silently `return` on an empty host
    field — without a prefill entry, clicking the button is a no-op that
    looks identical to a successful click (no error surfaces)."""
    mod = _import_scan_navigate()
    by_page = {t["page"]: t for t in mod._SCAN_TARGETS}
    assert by_page["Port Scan (TCP)"]["prefill"] == "<gateway>"
    assert by_page["Port Scan (UDP)"]["prefill"] == "<gateway>"


def test_cve_lookup_target_has_prefill():
    """_start_cve_lookup() needs manual text or rows in a different page's
    port-scan table that this whitelist never populates."""
    mod = _import_scan_navigate()
    by_page = {t["page"]: t for t in mod._SCAN_TARGETS}
    assert by_page["CVE Lookup"].get("prefill")


def test_discover_gateway_ip_returns_ipv4_shape():
    mod = _import_scan_navigate()
    ip = mod._discover_gateway_ip()
    parts = ip.split(".")
    assert len(parts) == 4
    assert all(p.isdigit() and 0 <= int(p) <= 255 for p in parts)
    assert parts[3] == "1"


def test_scan_targets_exclude_credentialed_and_lockout_risk():
    """Login Test (credentialed_scan) can lock real accounts on repeated
    automated runs — it must never appear in the whitelist."""
    mod = _import_scan_navigate()
    pages = {t["page"] for t in mod._SCAN_TARGETS}
    assert "Login Test" not in pages
    all_buttons = " ".join(b for t in mod._SCAN_TARGETS for b in t["buttons"]).lower()
    assert "credential" not in all_buttons


def test_scan_targets_exclude_tls_exposure_no_repeatable_trigger():
    """TLS & Exposure's only button is an EmptyStateCard CTA that disappears
    after the first host is added — not a safe repeatable click target."""
    mod = _import_scan_navigate()
    pages = {t["page"] for t in mod._SCAN_TARGETS}
    assert "TLS & Exposure" not in pages


def test_away_pages_reuses_monkey_test_safe_list():
    mod = _import_scan_navigate()
    assert mod._AWAY_PAGES == list(mod._mt._SAFE_PAGES)


def test_pick_away_page_excludes_current(tmp_path):
    mod = _import_scan_navigate()
    cfg = mod.ScanNavConfig(seed=1, output_dir=str(tmp_path))
    tester = mod.ScanNavigateTester(cfg)
    for _ in range(20):
        away = tester._pick_away_page("Home")
        assert away != "Home"


def test_config_defaults():
    mod = _import_scan_navigate()
    cfg = mod.ScanNavConfig()
    assert cfg.iterations == 60
    assert cfg.interrupt_delay_min == 1.0
    assert cfg.interrupt_delay_max == 6.0
    assert cfg.settle_delay_min == 2.0
    assert cfg.settle_delay_max == 6.0


def test_cli_help():
    result = subprocess.run(
        [sys.executable, str(TOOLS_ROOT / "scan_navigate_test.py"), "--help"],
        capture_output=True, text=True, timeout=15
    )
    assert result.returncode == 0
    combined = result.stdout + result.stderr
    assert "--interrupt-delay-min" in combined
    assert "--settle-delay-min" in combined


# ── Navigation is verified, not assumed (2026-12-06/07, focus model 2026-12-15) ──

@pytest.fixture
def desktop(monkeypatch):
    """Build a fake desktop whose keys go to the window in front, wired into the harness."""
    from tests._fake_palette_desktop import FakePaletteDesktop
    mod = _import_scan_navigate()

    def _make(**kw):
        return mod, FakePaletteDesktop(**kw).install(monkeypatch, mod._mt)
    return _make


_LOG = logging.getLogger("scan-navigate-test")
_PAGES = ["Port Scan (TCP)", "Port Scan (UDP)", "Port Scanner"]


def test_navigate_reaches_the_exact_page_and_logs_the_confirmation(desktop, caplog):
    """label[:6] ("Port S") matched three pages; "(" / ")" must be SendKeys-escaped (the fake
    rejects them bare)."""
    mod, win = desktop(pages=_PAGES)
    with caplog.at_level(logging.INFO):
        assert mod._navigate_to_page(win, "Port Scan (UDP)", _LOG) is True
    assert win.page == "Port Scan (UDP)"
    assert "breadcrumb confirmed" in caplog.text


def test_navigate_that_loses_the_keyboard_fails_and_closes_the_palette(desktop, caplog):
    """The old recovery Esc went to the main window, so the palette stayed open and the next
    Ctrl+K closed it: one lost navigation became two."""
    mod, win = desktop(pages=_PAGES, steal_after=4)
    with caplog.at_level(logging.INFO):
        assert mod._navigate_to_page(win, "Port Scan (TCP)", _LOG) is False
    assert "not confirmed" in caplog.text and "Navigated to" not in caplog.text
    assert win.text is None, "palette left open"
    assert mod._navigate_to_page(win, "Port Scan (TCP)", _LOG) is True


def test_navigate_waits_for_a_slow_palette_before_typing(desktop):
    """Letters typed before the palette has focus go to the main window and are lost."""
    mod, win = desktop(pages=_PAGES, open_delay=1.2)
    assert mod._navigate_to_page(win, "Port Scan (TCP)", _LOG) is True
    assert win.page == "Port Scan (TCP)"


def test_a_page_already_showing_is_not_a_successful_navigation(desktop):
    """4 of the 8 "confirmed" churn navigations of 2026-12-14 had not moved at all."""
    mod, win = desktop(page="Port Scan (TCP)", pages=_PAGES, ignores_enter=True)
    assert mod._navigate_to_page(win, "Port Scan (TCP)", _LOG) is False


def test_current_page_reads_the_breadcrumb_text_control(desktop):
    mod, win = desktop(page="Home")
    assert mod._mt._current_page(win) == "Home"
    win.descendants = lambda: []
    assert mod._mt._current_page(win) is None


def test_scan_click_skipped_when_navigation_is_not_confirmed(desktop, tmp_path, monkeypatch):
    mod, win = desktop(ignores_enter=True, pages=["Full Device Discovery"])
    cfg = mod.ScanNavConfig(seed=1, output_dir=str(tmp_path))
    tester = mod.ScanNavigateTester(cfg)
    tester._win = win
    clicked = []
    monkeypatch.setattr(mod, "_find_and_click_button",
                        lambda *a, **k: clicked.append(a) or "x")
    rec = tester._do_scan_navigate(1)
    assert rec.action == "nav_failed"
    assert clicked == []
