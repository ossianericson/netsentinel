"""Tests for tools/scan_navigate_test.py — import, whitelist safety, CLI wiring.

Run locally only:
    python -m pytest -m monkey

Never runs in CI (excluded by addopts in pyproject.toml).
"""
import importlib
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


# ── Navigation is verified, not assumed (2026-12-06/07 follow-up) ─────────────

class _Info:
    def __init__(self, ctype):
        self.control_type = ctype


class _Ctrl:
    def __init__(self, text, ctype="Text"):
        self._text = text
        self.element_info = _Info(ctype)

    def window_text(self):
        return self._text


class _FakeWin:
    """Records typed keys; the breadcrumb shows `lands_on` after ENTER."""

    def __init__(self, lands_on, section="Security Audit"):
        self.keys = []
        self._lands_on = lands_on
        self._section = section
        self._page = "Home"

    def type_keys(self, keys, **kwargs):
        self.keys.append(keys)
        if keys == "{ENTER}" and self._lands_on is not None:
            self._page = self._lands_on

    def descendants(self):
        crumb = f"{self._section}  ›  {self._page}" if self._page else ""
        return [_Ctrl("Port Scan (TCP)", "Button"), _Ctrl(crumb, "Text"), _Ctrl("other")]


@pytest.fixture
def _no_sleep(monkeypatch):
    mod = _import_scan_navigate()
    clock = [1000.0]   # fake clock: sleep() advances it, so confirm polling ends at once
    monkeypatch.setattr(mod.time, "time", lambda: clock[0])
    monkeypatch.setattr(mod.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    return mod


def test_navigate_types_the_full_label_with_sendkeys_escaping(_no_sleep):
    """label[:6] ("Port S") matched three pages; "(" / ")" are SendKeys grouping
    characters and must be escaped or the palette receives something else."""
    mod = _no_sleep
    win = _FakeWin(lands_on="Port Scan (TCP)")
    import logging
    assert mod._navigate_to_page(win, "Port Scan (TCP)", logging.getLogger("t")) is True
    assert "Port Scan {(}TCP{)}" in win.keys


def test_navigate_confirms_the_page_from_the_breadcrumb(_no_sleep, caplog):
    mod = _no_sleep
    win = _FakeWin(lands_on="Port Scan (TCP)")
    import logging
    with caplog.at_level(logging.INFO):
        assert mod._navigate_to_page(win, "Port Scan (TCP)", logging.getLogger("t")) is True
    assert "breadcrumb confirmed" in caplog.text


def test_navigate_reports_failure_when_the_page_did_not_change(_no_sleep, caplog):
    """The old code logged "Navigated to" without checking — a no-op palette looked
    identical to success, so the scan button was clicked on whatever page was showing."""
    mod = _no_sleep
    win = _FakeWin(lands_on="Port Scanner")
    import logging
    with caplog.at_level(logging.INFO):
        assert mod._navigate_to_page(win, "Port Scan (TCP)", logging.getLogger("t")) is False
    assert "not confirmed" in caplog.text and "'Port Scanner'" in caplog.text
    assert "Navigated to" not in caplog.text
    assert win.keys[-1] == "{ESC}"


def test_current_page_reads_the_breadcrumb_text_control():
    mod = _import_scan_navigate()
    assert mod._current_page(_FakeWin(lands_on=None, section="Discover")) == "Home"
    win = _FakeWin(lands_on=None)
    win._page = ""
    assert mod._current_page(win) is None


def test_scan_click_skipped_when_navigation_is_not_confirmed(_no_sleep, tmp_path, monkeypatch):
    mod = _no_sleep
    cfg = mod.ScanNavConfig(seed=1, output_dir=str(tmp_path))
    tester = mod.ScanNavigateTester(cfg)
    tester._win = _FakeWin(lands_on="Overview")
    clicked = []
    monkeypatch.setattr(mod, "_find_and_click_button",
                        lambda *a, **k: clicked.append(a) or "x")
    rec = tester._do_scan_navigate(1)
    assert rec.action == "nav_failed"
    assert clicked == []
