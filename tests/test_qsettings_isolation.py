"""The suite must not leave the developer's real `ui/theme` clobbered.

`ui/styles.py::apply_theme()` ends by calling `set_active_theme_name()`, which
persists "ui/theme" to the real QSettings store. `test_charts_theme_switch.py`
and `test_badge_medallion.py` drive the REAL `apply_theme("Arctic Clean")`, so a
full suite run rewrote the developer's own saved theme — verified live
2026-07-22: `Midnight Pro` before a run, `Arctic Clean` after. Those files
restore the prior value at the end, but only if they run to completion; a
mid-file failure left the developer stuck on the wrong theme.

**Why the store is not simply sandboxed** (both verified experimentally, so the
next person does not retry them):

* `QSettings.setDefaultFormat(IniFormat)` does NOT affect
  `QSettings(organization, application)` — that constructor hard-selects
  `NativeFormat`. `defaultFormat()` reports IniFormat while the instance's
  `format()` is still NativeFormat.
* `QSettings.setPath(NativeFormat, UserScope, ...)` has no effect on Windows,
  where NativeFormat is the registry. A redirect attempt wrote straight through
  to the real key.

So the first safety net was `conftest.py::_preserve_real_theme`, a
session-scoped autouse fixture whose finalizer runs even when tests fail.

It only covered `ui/theme`: by 2026-12 the suite had also written fake What's
Wrong? history and 3,497 `hardware/health/*` values into the real registry. Since
then conftest replaces `PyQt6.QtCore.QSettings` with a subclass that rewrites
the registry-backed constructor forms to IniFormat under the session's temp
directory (tests/_hermetic_qsettings.py, RULE-T8). That works where the two
attempts above failed because it changes which constructor runs rather than
asking Qt to reinterpret NativeFormat. This module guards both nets.
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest

CONFTEST = Path(__file__).resolve().parent / "conftest.py"


def _conftest_functions() -> dict[str, ast.FunctionDef]:
    tree = ast.parse(CONFTEST.read_text(encoding="utf-8"))
    return {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def test_conftest_defines_the_theme_preserving_fixture():
    funcs = _conftest_functions()
    assert "_preserve_real_theme" in funcs, (
        "conftest.py must define the _preserve_real_theme fixture. Without it a "
        "full test run permanently rewrites the developer's ui/theme to "
        "'Arctic Clean', because apply_theme() persists to the real QSettings "
        "and the theme tests drive the real apply_theme()."
    )


def test_theme_fixture_is_session_scoped_and_autouse():
    fn = _conftest_functions()["_preserve_real_theme"]
    decorators = [ast.unparse(d) for d in fn.decorator_list]
    joined = " ".join(decorators)

    assert "autouse=True" in joined, (
        "_preserve_real_theme must be autouse — an opt-in fixture protects "
        "nothing, since the offending theme tests do not request it."
    )
    assert 'scope="session"' in joined or "scope='session'" in joined, (
        "_preserve_real_theme must be session-scoped so it brackets the whole "
        "run, including the theme tests."
    )


def test_theme_fixture_restores_in_a_finally_block():
    """The restore must survive a red suite — that is the entire point."""
    fn = _conftest_functions()["_preserve_real_theme"]
    has_try_finally = any(
        isinstance(node, ast.Try) and node.finalbody for node in ast.walk(fn)
    )
    assert has_try_finally, (
        "_preserve_real_theme must restore inside a finally block; the original "
        "bug was precisely that the theme tests' own restore was skipped when a "
        "test failed part-way through."
    )


def test_theme_fixture_handles_a_previously_unset_key():
    """A dev with no saved theme must not gain a spurious one."""
    src = ast.unparse(_conftest_functions()["_preserve_real_theme"])
    assert "remove" in src and "None" in src, (
        "_preserve_real_theme must remove ui/theme when it was unset before the "
        "run, rather than writing back the literal None."
    )


@pytest.mark.parametrize("module_name", [
    "test_charts_theme_switch",
    "test_badge_medallion",
])
def test_known_real_apply_theme_callers_are_still_the_known_set(module_name):
    """If a new file starts driving the real apply_theme, surface it here.

    Not a failure condition on its own — these two are expected. It documents
    the blast radius so the next person knows where to look.
    """
    path = Path(__file__).resolve().parent / f"{module_name}.py"
    assert path.exists(), (
        f"{module_name}.py no longer exists — update this guard and the "
        "_preserve_real_theme docstring if the theme tests were reorganised."
    )


def test_conftest_defines_the_window_settings_preserving_fixture():
    funcs = _conftest_functions()
    assert "_preserve_real_window_settings" in funcs, (
        "conftest.py must define the _preserve_real_window_settings fixture. "
        "Without it, tests/_lazy_pages_child.py, tests/_startup_minimised_child.py "
        "and tests/_theme_switch_deferred_child.py each construct a real, "
        "never-shown Dashboard whose dash.close() unconditionally writes the "
        "developer's real on-disk NetSentinel.ini with a degenerate geometry "
        "(confirmed live via an MD5 hash of the file before/after a run)."
    )


def test_window_settings_fixture_is_session_scoped_and_autouse():
    fn = _conftest_functions()["_preserve_real_window_settings"]
    decorators = [ast.unparse(d) for d in fn.decorator_list]
    joined = " ".join(decorators)

    assert "autouse=True" in joined, (
        "_preserve_real_window_settings must be autouse — an opt-in fixture "
        "protects nothing, since the offending subprocess-child tests do not "
        "request it."
    )
    assert 'scope="session"' in joined or "scope='session'" in joined, (
        "_preserve_real_window_settings must be session-scoped so it brackets "
        "the whole run."
    )


def test_window_settings_fixture_restores_in_a_finally_block():
    """The restore must survive a red suite — that is the entire point."""
    fn = _conftest_functions()["_preserve_real_window_settings"]
    has_try_finally = any(
        isinstance(node, ast.Try) and node.finalbody for node in ast.walk(fn)
    )
    assert has_try_finally, (
        "_preserve_real_window_settings must restore inside a finally block; "
        "a subprocess child that crashes mid-test must not leave the "
        "developer's real NetSentinel.ini clobbered."
    )


@pytest.mark.parametrize("module_name", [
    "_lazy_pages_child",
    "_startup_minimised_child",
    "_theme_switch_deferred_child",
])
def test_known_dashboard_subprocess_children_redirect_settings_path(module_name):
    """Every subprocess child that constructs a real Dashboard must redirect
    ui.app_settings.settings_path before doing so — the session fixture above
    is the backstop, not a substitute for not corrupting the file in the
    first place transiently mid-run (other tests may read it in between).
    """
    path = Path(__file__).resolve().parent / f"{module_name}.py"
    assert path.exists(), (
        f"{module_name}.py no longer exists — update this guard if the "
        "subprocess-child tests were reorganised."
    )
    src = path.read_text(encoding="utf-8")
    assert "_app_settings.settings_path = " in src, (
        f"{module_name}.py constructs a real Dashboard and calls dash.close(), "
        "which runs the real closeEvent()/save_settings() -- it must redirect "
        "ui.app_settings.settings_path to an isolated temp file before "
        "constructing any Dashboard, or every test-suite run silently "
        "overwrites the developer's real window geometry."
    )


# ── Hermetic QSettings (RULE-T8) ─────────────────────────────────────────────

_TESTS_DIR = Path(__file__).resolve().parent


def test_organisation_qsettings_resolve_to_a_temporary_ini_file():
    import tempfile

    from PyQt6.QtCore import QSettings

    for qs in (QSettings("NetSentinel", "NetSentinel"), QSettings()):
        assert qs.format() == QSettings.Format.IniFormat, qs.fileName()
        tmp = Path(tempfile.gettempdir()).resolve()
        assert tmp in Path(qs.fileName()).resolve().parents, qs.fileName()


def test_production_modules_bind_the_hermetic_class():
    # Production code does `from PyQt6.QtCore import QSettings` at import time;
    # conftest must install the redirect before any of them is imported.
    from PyQt6 import QtCore

    from ui.pages import diagnosis_page
    from ui.pages import maintenance_page

    assert QtCore.QSettings.__module__ == "tests._hermetic_qsettings"
    assert diagnosis_page.QSettings is QtCore.QSettings
    assert maintenance_page.QSettings is QtCore.QSettings


@pytest.mark.skipif(sys.platform != "win32", reason="the registry is Windows-only")
def test_a_production_style_write_never_reaches_the_registry():
    import uuid
    import winreg

    from PyQt6.QtCore import QSettings

    name = f"probe_{uuid.uuid4().hex[:10]}"
    qs = QSettings("NetSentinel", "NetSentinel")
    qs.setValue(f"hermetic_probe/{name}", 1)
    qs.sync()
    path = r"Software\NetSentinel\NetSentinel\hermetic_probe"
    found = False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0,
                            winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
            try:
                winreg.QueryValueEx(key, name)
                found = True
                winreg.DeleteValue(key, name)       # never leave the probe behind
            except FileNotFoundError:
                found = False
    except FileNotFoundError:
        found = False
    assert not found, "QSettings('NetSentinel', 'NetSentinel') wrote the developer's real registry"


def _child_scripts():
    return sorted(_TESTS_DIR.glob("_*_child.py"))


@pytest.mark.parametrize("child", _child_scripts(), ids=lambda p: p.name)
def test_subprocess_children_install_the_redirect_before_qt_settings(child):
    # Children run outside pytest, so conftest never loads there.
    src = child.read_text(encoding="utf-8")
    if "QSettings" not in src and "Dashboard" not in src:
        pytest.skip("child touches no settings")
    assert "_hermetic_qsettings" in src, f"{child.name} must call _hermetic_qsettings.install()"
    install_at = re.search(r"^_install_hermetic_qsettings\(", src, re.M)
    first_qt = re.search(r"^(from|import) (PyQt6|ui)\b", src, re.M)
    assert install_at is not None, f"{child.name} imports the helper but never calls it"
    assert first_qt is not None and install_at.start() < first_qt.start(), (
        f"{child.name} installs the redirect after importing Qt/ui")
