"""A save that fails says so, and never ends the app (trust work, session 27).

In v2.8.0 five "save" and "open" buttons closed the whole app when the folder was gone or could
not be written to, and five more did nothing and said nothing. Found by a random clicker whose
disk says no. Two guards at the end look at every such place in the interface.
"""
from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtGui import QPixmap  # noqa: E402
from PyQt6.QtWidgets import QApplication, QFileDialog, QLabel, QListWidgetItem, QWidget  # noqa: E402

UI = Path(__file__).resolve().parent.parent / "ui"


@pytest.fixture(scope="module", autouse=True)
def qapp():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def said(monkeypatch):
    """Everything the user is told: toasts and dialogs."""
    from ui import error_display
    from ui.widgets import toast
    out: list = []
    monkeypatch.setattr(toast.ToastManager, "show", lambda text, *a, **k: out.append(text))
    monkeypatch.setattr(error_display, "run_dialog", lambda box: out.append(box.text()))
    monkeypatch.setattr("webbrowser.open", lambda *a, **k: True)
    return out


def _choose(monkeypatch, path) -> None:
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(path), "")))


def _lab_page():
    from ui.pages.lab_mode_page import LabModePage
    page = LabModePage()
    page._result_data = {"scenario_id": "dns", "completed_at": "2026-12-23T10:00:00", "scenario_title": "DNS"}
    return page


def _card_popup():
    from modules.diagnostic_card import build_card_data
    from ui.pages.overview_page import OverviewPage
    host = NS(_card_data=build_card_data(None, None, None), _render_pixmap=lambda: _picture(),
              _export_png=None, _export_html=None)
    return host, OverviewPage


def _picture() -> QPixmap:
    picture = QPixmap(8, 8)
    picture.fill(Qt.GlobalColor.red)
    return picture


def _lab_report(tmp_path):
    return _lab_page()._export_report, "The lab report could not be saved"


def _card_picture(tmp_path):
    host, page = _card_popup()
    return lambda: page._export_png(host), "The card could not be saved"


def _card_html(tmp_path):
    host, page = _card_popup()
    return lambda: page._export_html(host), "The card could not be saved"


def _network_doc(tmp_path):
    from ui.pages.network_doc_page import NetworkDocPage
    made = tmp_path / "netdoc.html"
    made.write_text("<html></html>", encoding="utf-8")
    host = NS(_last_path=str(made), _save_as=None, _status_lbl=MagicMock())
    return lambda: NetworkDocPage._save_as(host), "The network document could not be saved"


def _protocol_frame(tmp_path):
    from ui.pages.protocol_viz_page import ProtocolVizPage
    canvas = MagicMock()
    canvas.grab.return_value = _picture()
    host = NS(_canvas=canvas, _active_key="ARP", _save_canvas_image=None)
    return lambda: ProtocolVizPage._save_canvas_image(host), "The picture could not be saved"


def _protocol_storyboard(tmp_path):
    from ui.pages.protocol_viz_page import ProtocolVizPage
    host = NS(_canvas=MagicMock(), _active_key="ARP", _export_storyboard=None)
    return lambda: ProtocolVizPage._export_storyboard(host), "The picture could not be saved"


def _hardware_template(tmp_path):
    from ui.pages.plugin_guide import PluginGuide
    return PluginGuide()._on_save_template, "The template could not be saved"


SAVES = [_lab_report, _card_picture, _card_html, _network_doc, _protocol_frame, _protocol_storyboard,
         _hardware_template]


@pytest.mark.parametrize("make", SAVES, ids=lambda f: f.__name__.strip("_"))
def test_a_save_into_a_folder_that_is_gone_is_told(make, monkeypatch, said, tmp_path):
    monkeypatch.setattr("ui.pages.protocol_viz_page.build_storyboard_pixmap", lambda *a: _picture())
    save, text = make(tmp_path)
    _choose(monkeypatch, tmp_path / "gone" / "file.out")
    save()
    assert len(said) == 1 and said[0].startswith(text), said
    assert "folder does not exist" in said[0], "the user must read why"


@pytest.mark.parametrize("make", SAVES, ids=lambda f: f.__name__.strip("_"))
def test_a_save_that_works_writes_the_file_and_reports_no_failure(make, monkeypatch, said, tmp_path):
    monkeypatch.setattr("ui.pages.protocol_viz_page.build_storyboard_pixmap", lambda *a: _picture())
    save, _text = make(tmp_path)
    _choose(monkeypatch, tmp_path / "file.out")
    save()
    assert (tmp_path / "file.out").stat().st_size > 0 and not said


def test_the_lab_report_is_offered_in_a_folder_that_exists(monkeypatch, tmp_path):
    """Without the folder Qt suggests the program's own one, where an installed app may not write."""
    monkeypatch.setattr("modules.utils.get_app_data_dir", lambda: tmp_path)
    asked = []
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda _p, _t, where, *a, **k: (asked.append(Path(where)), ("", ""))[1]))
    _lab_page()._export_report()
    assert asked[0].parent == tmp_path / "reports" and asked[0].parent.is_dir()


# ── Reports page: open a report, open the folder ─────────────────────────────

def _reports_page(folder: Path):
    from ui.pages.reports_page import ReportsPage
    host = QWidget()                     # a real parent for the dialog
    host._txt_dir = NS(text=lambda: str(folder))
    host._checked_output_dir = lambda: ReportsPage._checked_output_dir(host)
    return host, ReportsPage


def test_a_report_folder_that_cannot_be_made_is_told(monkeypatch, said, tmp_path):
    (tmp_path / "file").write_text("x", encoding="utf-8")
    host, page = _reports_page(tmp_path / "file" / "reports")     # a folder inside a file
    opened = []
    monkeypatch.setattr("ui.pages.reports_page.QDesktopServices.openUrl", opened.append)
    page._open_output_folder(host)
    assert said == ["The report folder could not be opened."] and not opened


@pytest.mark.parametrize("opens, told", [(True, []), (False, ["The report could not be opened."])])
def test_a_report_no_program_opens_is_told(opens, told, monkeypatch, said, tmp_path):
    report = tmp_path / "report.html"
    report.write_text("x", encoding="utf-8")
    item = QListWidgetItem("report")
    item.setData(Qt.ItemDataRole.UserRole, str(report))
    seen = []
    monkeypatch.setattr("ui.pages.reports_page.QDesktopServices.openUrl",
                        lambda url: (seen.append(Path(url.toLocalFile())), opens)[1])
    host, page = _reports_page(tmp_path)
    page._open_report(host, item)
    assert seen == [report] and said == told


# ── The system's own pages ───────────────────────────────────────────────────

def test_a_blocked_windows_settings_page_does_not_end_the_app(monkeypatch, said):
    from ui import tabs_network

    def blocked(_uri):
        raise OSError(1155, "No application is associated with the specified file")
    monkeypatch.setattr(tabs_network.os, "startfile", blocked, raising=False)
    tabs_network._open_system_page("ms-settings:network-wifi")
    assert said == ["This settings page could not be opened"]


# ── Guards over the whole interface ──────────────────────────────────────────

def _functions(kinds=(ast.FunctionDef, ast.AsyncFunctionDef)):
    for path in sorted(UI.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, kinds):
                yield f"{path.relative_to(UI.parent).as_posix()}::{node.name}", node


def test_every_save_dialog_handles_a_failure():
    """``except: pass`` does not count: the user believes that the file is there."""
    silent = []
    for name, node in _functions():
        calls = {ast.unparse(c.func) for c in ast.walk(node) if isinstance(c, ast.Call)}
        if not any(c.endswith("getSaveFileName") for c in calls):
            continue
        handlers = [h for t in ast.walk(node) if isinstance(t, ast.Try) for h in t.handlers]
        by_a_worker = any(c.endswith(".failed.connect") for c in calls)     # which tells the page
        if not by_a_worker and not any(not isinstance(h.body[0], ast.Pass) for h in handlers):
            silent.append(name)
    assert not silent, f"a save that fails is not told in: {silent}"


_RAISES = {"write_text", "write_bytes", "read_text", "read_bytes", "mkdir", "makedirs", "unlink", "rmdir",
           "touch", "startfile", "Popen", "check_output", "check_call", "copy2", "copyfile", "copytree",
           "rmtree", "listdir", "scandir", "iterdir", "extractall"}
#: In a function whose callers may see the error, or which has nowhere else to go.
_ALLOWED = {
    "ui/app_settings.py::settings_path",         # the last fallback, before there is a window
    "ui/pages/lab_mode_page.py::_export_report",  # the app's own data folder
    "ui/error_display.py::save_png",              # raises on purpose, for its callers
}


def test_no_file_or_program_call_in_the_interface_is_unprotected():
    """An error in a button's function closes the app: nothing above it catches one."""
    bare: list = []

    def walk(node, name, safe):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            safe = False
        if isinstance(node, ast.Try):
            for child in node.body:
                walk(child, name, True)
            for child in [c for h in node.handlers for c in h.body] + node.orelse + node.finalbody:
                walk(child, name, safe)
            return
        if isinstance(node, ast.Call) and not safe:
            what = ast.unparse(node.func)
            last = what.rsplit(".", 1)[-1]
            if last in _RAISES or what in ("open", "subprocess.run", "os.remove", "os.replace", "shutil.move"):
                bare.append(f"{name} ({what})")
        for child in ast.iter_child_nodes(node):
            walk(child, name, safe)

    for name, node in _functions():
        if name not in _ALLOWED:
            walk(node, name, False)
    assert not sorted(set(bare)), sorted(set(bare))


def test_the_helper_gives_the_systems_reason(tmp_path):
    from ui.error_display import save_png
    save_png(_picture(), str(tmp_path / "ok.png"))
    assert (tmp_path / "ok.png").read_bytes()[:4] == b"\x89PNG"
    with pytest.raises(FileNotFoundError):
        save_png(_picture(), str(tmp_path / "gone" / "x.png"))
    with pytest.raises(OSError):
        save_png(QPixmap(), str(tmp_path / "nothing.png"))


def test_the_page_stays_usable(monkeypatch, said, tmp_path):
    """The failed save leaves the label alone: it must not say "Saved to"."""
    from ui.pages.network_doc_page import NetworkDocPage
    made = tmp_path / "netdoc.html"
    made.write_text("x", encoding="utf-8")
    label = QLabel("✓  Saved: before")
    host = NS(_last_path=str(made), _save_as=None, _status_lbl=label)
    _choose(monkeypatch, tmp_path / "gone" / "x.html")
    NetworkDocPage._save_as(host)
    assert label.text() == "✓  Saved: before"
