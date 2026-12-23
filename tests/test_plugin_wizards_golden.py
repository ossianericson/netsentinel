"""The two "new plugin" wizards write a plugin that works, whatever is typed (trust work, session 27).

In v2.8.0 a quote in the name or the description made a broken Python file, a very long name closed
the app, and the hardware wizard wrote over a plugin of the same name that someone had finished.
"""
from __future__ import annotations

import importlib.util
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import (  # noqa: E402
    QApplication, QDialog, QDialogButtonBox, QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget, QWidget,
)

NAMES = ['Check the "NAS"', r"C:\new\x41\N{x}", "it's 100 % {fine}", 'three """ quotes', 'ends with "', "a" * 300, "åäö 日本",
         "-+*/"]


@pytest.fixture(scope="module", autouse=True)
def _app():
    yield QApplication.instance() or QApplication([])


def _module(path):
    spec = importlib.util.spec_from_file_location("made_by_wizard", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ── Recon Plugins → New Scan Plugin ──────────────────────────────────────────

def _new_scan_plugin(monkeypatch, folder, *typed) -> list:
    """Fill the wizard's fields in order and press OK. Returns the files in the folder afterwards."""
    from ui import tabs_recon

    def fill(dlg):
        for edit, text in zip(dlg.findChildren(QLineEdit), typed):
            edit.setText(text)
        dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(tabs_recon, "run_dialog", fill)
    monkeypatch.setattr("modules.plugin_system.plugins_dir", lambda: folder)
    host = NS(_plugin_list_table=QTableWidget(), _plugin_status=QLabel(), _reload_plugins=lambda: None)
    mixin = next(c for c in vars(tabs_recon).values() if isinstance(c, type) and "_new_scan_plugin_wizard" in vars(c))
    mixin._new_scan_plugin_wizard(host)
    return sorted(folder.glob("*.py"))


@pytest.mark.parametrize("text", NAMES)
def test_a_scan_plugin_keeps_the_typed_text_and_loads(text, monkeypatch, tmp_path):
    from modules.plugin_system import validate_scan_plugin
    (made,) = _new_scan_plugin(monkeypatch, tmp_path, text, text, f"ports, {text.replace(',', '')}")
    assert validate_scan_plugin(made) == []
    meta = _module(made).PLUGIN_META
    assert meta["name"] == text.strip() and meta["description"] == text.strip()
    assert meta["tags"][0] == "ports" and meta["tags"][1] == text.strip()


def test_a_second_scan_plugin_of_the_same_name_gets_its_own_file(monkeypatch, tmp_path):
    first = _new_scan_plugin(monkeypatch, tmp_path, "My check")
    first[0].write_text("# finished work\n", encoding="utf-8")
    assert len(_new_scan_plugin(monkeypatch, tmp_path, "My check")) == 2
    assert first[0].read_text(encoding="utf-8") == "# finished work\n"


# ── Hardware → New Plugin ────────────────────────────────────────────────────

def _new_hardware_plugin(monkeypatch, folder, *typed, button="") -> str:
    """Name, IP, credential label, PyPI package, author. Returns the path shown before Create was pressed."""
    from ui.pages import plugin_wizard_mixin as wizard
    shown = []

    def fill(dlg):
        if isinstance(dlg, QMessageBox):
            for b in dlg.buttons():
                if b.text() == button:
                    b.click()
            return 0
        for edit, text in zip(dlg.findChildren(QLineEdit), typed):
            edit.setText(text)
        shown.extend(l.text() for l in dlg.findChildren(QLabel) if l.text().startswith("Will be created at"))
        next(b for b in dlg.findChildren(QPushButton) if b.text() == "Create Plugin").click()
        return dlg.result()

    monkeypatch.setattr(wizard, "run_dialog", fill)
    monkeypatch.setattr("modules.utils.get_app_data_dir", lambda: folder)

    class Page(wizard._PluginWizardMixin, QWidget):
        def _set_status(self, *a, **k):
            pass

    page = Page()
    getattr(page, next(n for n in vars(wizard._PluginWizardMixin) if n.startswith("_on_create")))()
    return shown[0]


@pytest.mark.parametrize("text", NAMES)
def test_a_hardware_plugin_keeps_the_typed_text_and_loads(text, monkeypatch, tmp_path):
    from modules.plugin_tools import validate_plugin
    shown = _new_hardware_plugin(monkeypatch, tmp_path, text, "192.168.1.1", text, "", text)
    (made,) = (tmp_path / "plugins").glob("*.py")
    assert str(made) in shown, "the wizard must show the name that it writes"
    result = validate_plugin(str(made))
    assert result.ok, [i.message for i in result.issues]
    module = _module(made)
    assert module.HARDWARE_NAME == text.strip() and module.CREDENTIAL_LABEL == text.strip()


def test_a_finished_hardware_plugin_is_not_written_over(monkeypatch, tmp_path):
    _new_hardware_plugin(monkeypatch, tmp_path, "My Router", "192.168.1.1")
    (mine,) = (tmp_path / "plugins").glob("*.py")
    mine.write_text("# a week of work\n", encoding="utf-8")
    shown = _new_hardware_plugin(monkeypatch, tmp_path, "My Router", "192.168.1.1")
    assert mine.read_text(encoding="utf-8") == "# a week of work\n"
    (new,) = [p for p in (tmp_path / "plugins").glob("*.py") if p != mine]
    assert str(new) in shown


@pytest.mark.parametrize("can_edit", [True, False])
def test_open_in_editor_edits_on_windows_and_never_runs_the_file(can_edit, monkeypatch, tmp_path):
    from ui.pages import plugin_wizard_mixin as wizard
    done = []

    def startfile(path, verb="open"):
        done.append(verb)
        if not can_edit:
            raise OSError(1155, "No application is associated with the specified file")

    monkeypatch.setattr(wizard, "sys", NS(platform="win32"))
    monkeypatch.setattr(wizard.os, "startfile", startfile, raising=False)
    monkeypatch.setattr(wizard.subprocess, "Popen", lambda args: done.append(args[0]))
    _new_hardware_plugin(monkeypatch, tmp_path, "My Router", "192.168.1.1", button="Open in editor")
    assert done == (["edit"] if can_edit else ["edit", "notepad.exe"])
