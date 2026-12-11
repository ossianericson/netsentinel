"""modules/app_paths.py — the per-user data directory, in a leaf module (RULE 23, RULE-LINT5).

get_app_data_dir() lives here so that modules/probe_settings.py can find its file
without importing modules/utils.py, which imports probe_settings back (CodeQL
py/cyclic-import #1674/#1675 in v2.6.2).
"""
import ast
from pathlib import Path

import modules.app_paths as app_paths
import modules.utils as utils

_REPO = Path(__file__).resolve().parent.parent
_FIRST_PARTY = ("modules", "ui", "workers")


def _imported_modules(path: Path) -> set[str]:
    """Every module a file imports, at any depth (CodeQL counts function-level imports)."""
    out: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
            out.update(f"{node.module}.{a.name}" for a in node.names)
    return out


def test_windows_dir_is_localappdata_netsentinel(monkeypatch, tmp_path):
    monkeypatch.setattr(app_paths.platform, "system", lambda: "Windows")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    d = app_paths.get_app_data_dir()
    assert d == tmp_path / "NetSentinel"
    assert d.is_dir()


def test_linux_dir_honours_xdg_config_home(monkeypatch, tmp_path):
    monkeypatch.setattr(app_paths.platform, "system", lambda: "Linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert app_paths.get_app_data_dir() == tmp_path / "NetSentinel"


def test_utils_re_exports_the_same_function():
    assert utils.get_app_data_dir is app_paths.get_app_data_dir


def test_app_paths_is_a_leaf():
    mods = _imported_modules(_REPO / "modules" / "app_paths.py")
    assert not {m for m in mods if m.split(".")[0] in _FIRST_PARTY}


def test_probe_settings_does_not_import_utils():
    # utils.get_local_ip() imports probe_settings; any import back is a CodeQL cycle.
    mods = _imported_modules(_REPO / "modules" / "probe_settings.py")
    assert not {m for m in mods if m == "modules.utils" or m.startswith("modules.utils.")}
