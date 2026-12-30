"""Tests for ui/pages/automation_page.py's RuleEditorDialog (F-37)."""
from __future__ import annotations

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtWidgets import QApplication  # noqa: E402

from modules.automation_hooks import AutomationRule  # noqa: E402


def _cleanup(w):
    app = QApplication.instance()
    try:
        w.deleteLater()
    except RuntimeError:
        pass  # non-fatal — already deleted
    if app:
        for _ in range(3):
            app.processEvents()


def test_webhook_field_prefilled_from_existing_rule():
    from ui.pages.automation_page import RuleEditorDialog
    rule = AutomationRule(name="Existing", webhook_url="https://hooks.slack.com/services/x")
    dlg = RuleEditorDialog(rule=rule)
    assert dlg._webhook_url.text() == "https://hooks.slack.com/services/x"
    _cleanup(dlg)


def test_commit_saves_webhook_url_into_rule():
    from ui.pages.automation_page import RuleEditorDialog
    dlg = RuleEditorDialog(rule=None)
    dlg._name.setText("New Rule")
    dlg._webhook_url.setText("https://discord.com/api/webhooks/1/abc")
    dlg._commit()
    assert dlg.get_rule().webhook_url == "https://discord.com/api/webhooks/1/abc"
    _cleanup(dlg)


def test_a_template_rule_runs_from_the_page_and_reads_like_words(monkeypatch, tmp_path):
    """Template, OK, and the button Test: the whole way that a user goes, without another program."""
    import subprocess
    from PyQt6.QtTest import QTest
    from modules import automation_hooks as hooks
    from ui.pages import automation_page as page_module
    monkeypatch.setattr(hooks, "get_app_data_dir", lambda: tmp_path)
    engine = hooks.AutomationEngine()
    monkeypatch.setattr(page_module, "get_engine", lambda: engine)
    monkeypatch.setattr(page_module, "run_dialog", lambda dlg: dlg._commit() or dlg.result())
    monkeypatch.setattr(subprocess, "Popen", lambda argv, **_: pytest.fail(f"it started {argv[0]}"))
    page = page_module.AutomationPage()
    page._add_template(hooks.template_wol)
    page._add_template(hooks.template_log_to_file)
    assert [page._table.item(row, 3).text() for row in range(2)] == ["Wake-on-LAN (built in)", "Log to a file (built in)"]
    page._table.selectRow(1)
    page._test_rule()
    for _ in range(100):
        if "Done" in page._log.toPlainText():
            break
        QTest.qWait(20)
    assert "Written to" in page._log.toPlainText()
    assert (tmp_path / "automation_events.jsonl").read_text(encoding="utf-8").count("\n") == 1
    page._test_worker.wait(2000)
    _cleanup(page)
