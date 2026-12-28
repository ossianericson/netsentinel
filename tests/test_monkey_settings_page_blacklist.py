"""
Guards tools/monkey_test.py's _BLACKLIST against Windows Settings openers.

WHY THIS EXISTS
---------------
The 2026-12-26 chaos run (run_20261226_225923) lost every monkey and soak phase
to one window. The first systematic sweep clicked Network Info's "Wi-Fi Settings"
and "Firewall & Security" buttons, which open the system Settings app through an
``ms-settings:`` URI. Settings belongs to ApplicationFrameHost.exe, which the
harness treats as a system window and will not close (closing one can raise the
Shut Down dialog), and it outlives the app. It held the foreground for the next
90 minutes: every iteration was skipped, the restart escape hatch could not help,
and each phase ended as a "crash" after 20 skipped iterations.

An external window the harness cannot dismiss is the app-lifecycle reason
RULE-CHAOS2 allows for excluding a control. Every button that opens an
``ms-settings:`` page must therefore be blacklisted, and a new one must not slip
past silently.

HOW
---
Every ``("label", "ms-settings:…")`` pair under ui/ is a button label next to the
page it opens. Assert the label, as UIA names it, is blacklisted, and that no
blacklist pattern added for these hides a nav page.

Plain-import test (no UIA session), like test_monkey_file_dialog_blacklist.py.
"""
import ast
import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
UI = REPO / "ui"

# The _BLACKLIST entries added for these buttons.
_SETTINGS_PATTERNS = (
    "wi-fi settings", "ethernet settings", "network status", "vpn settings",
    "firewall & security",
)


@pytest.fixture(scope="module")
def monkey():
    """Import tools/monkey_test.py without running its CLI."""
    spec = importlib.util.spec_from_file_location(
        "monkey_test_settings_mod", REPO / "tools" / "monkey_test.py"
    )
    mod = importlib.util.module_from_spec(spec)
    argv = sys.argv
    sys.argv = ["monkey_test.py"]
    try:
        spec.loader.exec_module(mod)
    except ImportError:
        pytest.skip("pywinauto/psutil not installed (dev-only dependency)")
    except SystemExit:
        pass  # argparse ran; module object is still populated
    finally:
        sys.argv = argv
    return mod


def _uia_name(text: str) -> str:
    """Qt strips mnemonic ampersands from a button's accessible name."""
    return text.replace("&&", "\0").replace("&", "").replace("\0", "&")


def _settings_openers():
    """(file, label) for every ("label", "ms-settings:…") tuple under ui/."""
    found = []
    for path in sorted(UI.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Tuple) or len(node.elts) != 2:
                continue
            label, uri = node.elts
            if (isinstance(label, ast.Constant) and isinstance(label.value, str)
                    and isinstance(uri, ast.Constant) and isinstance(uri.value, str)
                    and uri.value.startswith("ms-settings:")):
                found.append((path.relative_to(REPO).as_posix(), label.value))
    return found


def test_settings_openers_are_found():
    """The scan must see the known buttons, or the next test proves nothing."""
    labels = {label for _f, label in _settings_openers()}
    assert "Wi-Fi Settings" in labels
    assert "Firewall && Security" in labels


@pytest.mark.parametrize("where,label", _settings_openers())
def test_every_settings_opener_is_blacklisted(monkey, where, label):
    name = _uia_name(label)
    assert monkey._is_blacklisted(name, ""), (
        f"{where}: button {name!r} opens a Windows Settings page the harness cannot "
        f"close (RULE-CHAOS2). Add a pattern for it to _BLACKLIST in tools/monkey_test.py."
    )


def test_settings_patterns_hide_no_nav_page(monkey):
    """The new patterns must not take a nav page out of chaos coverage."""
    from ui.nav.labels import NavLabel
    hidden = [
        lbl.value for lbl in NavLabel
        if any(pat in lbl.value.lower() for pat in _SETTINGS_PATTERNS)
    ]
    assert hidden == []
