"""A hardware integration that ships with the app ships with its library.

Six of the ten said "requires pip install …" inside an app that cannot install anything: "Install"
opened a window that ran pip in some other Python on the PC, or failed because there was none.
"""
from __future__ import annotations

import ast
import re
from importlib.metadata import packages_distributions, version
from pathlib import Path

import pytest
from packaging.requirements import Requirement

import app
from tests.test_spec_hiddenimports import _built_on

ROOT = Path(__file__).resolve().parents[1]
_SPEC = (ROOT / "NetSentinel.spec").read_text(encoding="utf-8")
SHIPPED = sorted(re.findall(r'\("plugins/(\w+_plugin\.py)", "plugins"\)', _SPEC))


def _constants(plugin: str) -> dict:
    tree = ast.parse((ROOT / "plugins" / plugin).read_text(encoding="utf-8"))
    return {node.targets[0].id: node.value.value for node in tree.body
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Constant)}


NEEDS_A_LIBRARY = {p: c["PYPI_PACKAGE"] for p in SHIPPED if (c := _constants(p)).get("PYPI_PACKAGE")}


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _requirements() -> dict[str, Requirement]:
    lines = (line.split("#")[0].strip() for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines())
    return {_norm(r.name): r for r in (Requirement(line) for line in lines if line)}


def test_the_seven_are_the_ones_we_know():
    assert sorted(NEEDS_A_LIBRARY) == ["asus_plugin.py", "deco_plugin.py", "fritzbox_plugin.py",
                                       "mikrotik_plugin.py", "netgear_plugin.py", "openwrt_plugin.py",
                                       "unifi_plugin.py"]


@pytest.mark.parametrize("plugin", NEEDS_A_LIBRARY)
def test_the_library_is_installed_with_the_app(plugin):
    needed = _requirements().get(_norm(NEEDS_A_LIBRARY[plugin]))
    assert needed is not None, f"{NEEDS_A_LIBRARY[plugin]} is not in requirements.txt"
    assert needed.specifier.contains(version(needed.name)), "the tests run against another version"


@pytest.mark.parametrize("plugin", NEEDS_A_LIBRARY)
def test_the_library_is_in_the_build_with_its_licence(plugin, monkeypatch):
    module = NEEDS_A_LIBRARY[plugin].replace("-", "_")
    options = _built_on("win32", monkeypatch).options
    assert module in options["hiddenimports"]
    project = next(p for p in packages_distributions()[module])
    metadata = [Path(src) for src, _dest in options["datas"] if _norm(project) in _norm(Path(src).name)]
    assert metadata and any(f.name.lower().startswith("licen") for f in metadata[0].rglob("*"))


def test_the_start_check_of_the_built_app_imports_what_the_plugins_import():
    """--smoke runs in every built app before a release. Nothing it checks is written by hand."""
    by_plugins = dict(app._plugin_imports())
    assert "AsusRouter" in by_plugins["asusrouter"]
    assert "ARClientsSourceUniversal" in by_plugins["asusrouter.modules.clients"]
    assert by_plugins["openwrt_luci_rpc.exceptions"] == ["PageNotFoundError"]
    for package in NEEDS_A_LIBRARY.values():
        module = package.replace("-", "_") if package != "tplinkrouterc6u" else "modules.deco_client"
        assert any(name == module or name.startswith(module + ".") for name in by_plugins), module


@pytest.mark.parametrize("plugin", SHIPPED)
def test_no_integration_asks_the_user_to_run_pip(plugin):
    assert "pip" not in _constants(plugin)["DESCRIPTION"]


@pytest.mark.parametrize("plugin", [*sorted(set(NEEDS_A_LIBRARY) - {"deco_plugin.py"}), "synology_plugin.py"])
def test_what_an_integration_can_fail_with_is_worded_the_same_everywhere(plugin):
    """These seven share one text of _fmt_err(), and all but ASUS one of _failure(). A copy that is
    corrected alone leaves the others as they were."""
    def words(name: str, *between: str) -> str:
        text = (ROOT / "plugins" / name).read_text(encoding="utf-8")
        start = text.index(between[0])
        return text[start:text.index("\n\n\n", text.index(between[-1], start))]
    assert words(plugin, "class _Problem(", "def _fmt_err(") == words("unifi_plugin.py", "class _Problem(", "def _fmt_err(")
    if plugin != "asus_plugin.py":
        assert words(plugin, "def _failure(") == words("unifi_plugin.py", "def _failure(")
