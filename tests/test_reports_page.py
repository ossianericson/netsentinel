"""Network Health Report page — the output-folder field (ARCH RULE 23, RULE-A2, RULE-T7).

2026-12-14 chaos run: the monkey typed "test@example.com" into the folder field, and the next
Apply + Generate Now wrote two reports into the repo root, the source launch's CWD. A folder
that is not absolute must be refused with a translated error and must never reach a write.
"""
from __future__ import annotations

from pathlib import Path

import pytest

try:
    from PyQt6.QtWidgets import QApplication
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)

from ui.pages import reports_page

_REFUSED_KEY = "report_folder_not_absolute"


class _FakeWorker:
    def __init__(self):
        self.configs: list = []
        self.triggered = 0

    def set_config(self, config) -> None:
        self.configs.append(config)

    def trigger_now(self) -> None:
        self.triggered += 1


@pytest.fixture
def cwd(tmp_path, monkeypatch):
    d = tmp_path / "cwd"
    d.mkdir()
    monkeypatch.chdir(d)
    return d


@pytest.fixture
def dialogs(monkeypatch):
    shown: list = []
    monkeypatch.setattr(reports_page, "show_error_dialog",
                        lambda parent, raw, spec, **k: shown.append((raw, spec)))
    return shown


@pytest.fixture
def opened(monkeypatch):
    urls: list = []
    monkeypatch.setattr(reports_page.QDesktopServices, "openUrl",
                        staticmethod(lambda url: urls.append(url) or True))
    return urls


@pytest.fixture
def page():
    p = reports_page.ReportsPage(store=None)
    yield p
    try:
        p.deleteLater()
    except RuntimeError:
        pass  # already deleted by Qt
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()


def _refused(dialogs) -> bool:
    return [getattr(spec, "key", None) for _raw, spec in dialogs] == [_REFUSED_KEY]


@pytest.mark.parametrize("typed", ["test@example.com", ""])
def test_apply_refuses_a_relative_folder_and_keeps_the_old_config(page, cwd, dialogs, typed):
    worker = _FakeWorker()
    page.set_worker(worker)
    page._txt_dir.setText(typed)

    page._btn_apply.click()

    assert worker.configs == [], "a relative folder reached the report worker"
    assert _refused(dialogs), f"no translated refusal shown: {dialogs}"
    assert list(cwd.iterdir()) == []


def test_generate_now_without_worker_refuses_and_writes_nothing(page, cwd, dialogs):
    page._txt_dir.setText("test@example.com")

    page._btn_now.click()

    assert list(cwd.iterdir()) == [], "a report landed in the working directory"
    assert _refused(dialogs), f"no translated refusal shown: {dialogs}"
    assert page._btn_now.isEnabled() and page._btn_now.text() == "Generate Now"


def test_open_folder_refuses_a_relative_folder_and_creates_nothing(page, cwd, dialogs, opened):
    page._txt_dir.setText("test@example.com")

    page._btn_open_folder.click()

    assert list(cwd.iterdir()) == [], "Open Folder created a folder in the working directory"
    assert opened == []
    assert _refused(dialogs), f"no translated refusal shown: {dialogs}"


def _report_failure_shown(page) -> bool:
    from PyQt6.QtWidgets import QLabel
    return any("The report could not be created" in lbl.text()
               and "Check the report folder" in lbl.text()
               for lbl in page.findChildren(QLabel))


def test_a_worker_error_frees_the_button_and_says_what_failed(page):
    # RULE-SURF1: the error slot only bumped a counter, so Generate Now stayed disabled on
    # "Generating…" for the rest of the session and nothing said the report had failed.
    page.set_worker(_FakeWorker())
    page._btn_now.click()
    assert page._btn_now.text() == "Generating…"

    page.on_worker_error("PermissionError: [Errno 13] Permission denied: 'C:\\\\Reports'")

    assert page._btn_now.isEnabled() and page._btn_now.text() == "Generate Now"
    assert _report_failure_shown(page)
    assert page._kpi_errors.text() == "1"


def test_a_failed_report_without_worker_is_shown_not_swallowed(page, tmp_path):
    # store=None makes generate_status_report() raise — a real failure, not a stub.
    page._txt_dir.setText(str(tmp_path / "Reports"))

    page._btn_now.click()

    assert page._btn_now.isEnabled() and page._btn_now.text() == "Generate Now"
    assert _report_failure_shown(page)


def test_a_saved_report_clears_the_failure(page, tmp_path):
    page.set_worker(_FakeWorker())
    page.on_worker_error("boom")

    page.on_report_saved(str(tmp_path / "netsentinel-report-20261214_190000.html"))

    assert not _report_failure_shown(page)


def test_an_absolute_folder_still_reaches_the_worker(page, tmp_path, cwd, dialogs):
    worker = _FakeWorker()
    page.set_worker(worker)
    target = tmp_path / "Reports"
    page._txt_dir.setText(str(target))

    page._btn_apply.click()

    assert dialogs == []
    assert [Path(c.output_dir) for c in worker.configs] == [target]
