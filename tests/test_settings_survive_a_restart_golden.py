"""What the user sets is still set after the next start (trust work, session 27).

Found by changing every control in the app, starting it again and comparing. Three faults of
v2.8.0: the hour of the daily briefing and the time of the weekly digest went back to the default
at every start, and "Apply Settings" of the automatic reports lasted until the app was closed. The
fourth, the AbuseIPDB key that a start deleted, is in ``test_refused_secrets_golden.py``.
"""
from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtCore import QSettings  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

GROUPS = ("notif", "briefing", "alerts", "reports")


@pytest.fixture(autouse=True)
def settings():
    app = QApplication.instance() or QApplication([])
    qs = QSettings("NetSentinel", "NetSentinel")
    for group in GROUPS:
        qs.remove(group)
    yield qs
    for group in GROUPS:
        qs.remove(group)
    del app


CARDS = [
    ("_chk_weekly_digest", "_combo_digest_time", "17:00", "notif/weekly_digest_time"),
    ("_chk_morning_briefing", "_spin_briefing_hour", 6, "briefing/hour"),
    ("_chk_quiet_notify", "_spin_quiet_notify_hour", 6, "alerts/quiet_notify_hour"),
]


@pytest.mark.parametrize("box, when, value, key", CARDS, ids=["weekly digest", "daily briefing", "all quiet"])
def test_the_time_of_a_summary_survives_a_restart(box, when, value, key, settings):
    from ui.pages.notifications_page import NotificationsPage

    def shown(page):
        field = getattr(page, when)
        return field.currentText() if isinstance(value, str) else field.value()

    page = NotificationsPage()
    getattr(page, box).setChecked(True)
    field = getattr(page, when)
    field.setCurrentText(value) if isinstance(value, str) else field.setValue(value)
    for _start in range(2):
        page = NotificationsPage()
        assert getattr(page, box).isChecked() and shown(page) == value
        assert type(value)(settings.value(key)) == value


def test_the_report_schedule_survives_a_restart(tmp_path, settings):
    from ui.pages.reports_page import ReportsPage, stored_report_config
    first = stored_report_config()
    assert first.enabled and first.interval_hours == 24 and first.output_dir == Path.home() / "NetSentinel-Reports"

    page = ReportsPage(store=None)
    given: list = []
    page.set_worker(NS(set_config=given.append))
    page._chk_enabled.setChecked(False)
    page._spin_hours.setValue(168)
    page._txt_dir.setText(str(tmp_path))
    page._apply_settings()

    for config in (given[0], stored_report_config()):
        assert (config.enabled, config.interval_hours, config.output_dir) == (False, 168, tmp_path)
    again = ReportsPage(store=None)
    assert not again._chk_enabled.isChecked()
    assert again._spin_hours.value() == 168 and again._txt_dir.text() == str(tmp_path)


def test_reports_that_are_switched_off_stay_off_from_the_first_second(tmp_path, settings):
    """The worker starts before the page exists, so it reads the stored schedule itself."""
    from modules.report_scheduler import ReportScheduler
    from ui.pages.reports_page import stored_report_config
    settings.setValue("reports/enabled", False)
    settings.setValue("reports/output_dir", str(tmp_path))
    assert not ReportScheduler(store=None, config=stored_report_config()).is_due()
    source = (Path(__file__).resolve().parent.parent / "app.py").read_text(encoding="utf-8")
    assert "ReportSchedulerWorker(store=store, config=stored_report_config())" in source


@pytest.mark.parametrize("bad", ["", "reports", "."])
def test_a_folder_that_is_not_a_full_path_falls_back(bad, settings):
    from ui.pages.reports_page import stored_report_config
    settings.setValue("reports/output_dir", bad)
    assert stored_report_config().output_dir == Path.home() / "NetSentinel-Reports"


# ── One settings file, also on Linux ─────────────────────────────────────────
#
# QSettings() without a name takes the app's own name, "netsentinel" in small letters. Windows
# and macOS do not see the difference; Linux has two files then. "5G Modem signal" and "Mesh
# router status" were stored in one and read from the other: on Linux they were never logged.

# What only ever used the nameless one. It stays there, so nobody loses it.
SMALL_LETTERS = {"experimental/lab_visuals", "experimental/protoviz_live", "lab/progress",
                 "network_map/active_view", "network_map/layout", "protoviz/speed"}


def _keys_of(path: Path) -> list[tuple[bool, str]]:
    """(through a QSettings() without a name?, key) for every setting a source file uses."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    texts = {t.id: n.value.value for n in ast.walk(tree)
             if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
             for t in n.targets if isinstance(t, ast.Name)}
    called = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
              for a in n.names if a.name == "QSettings"}

    def nameless(node):
        """True or False for a QSettings(...) call, None for anything else."""
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") in called:
            return not node.args if not node.args or isinstance(node.args[0], ast.Constant) else None
        return None

    def key(node):
        if isinstance(node, ast.JoinedStr):
            return "".join(p.value if isinstance(p, ast.Constant) else "*" for p in node.values)
        return str(node.value) if isinstance(node, ast.Constant) else texts.get(getattr(node, "id", ""), "?")

    found = []
    for func in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)):
        inside = list(ast.walk(func))
        named = {t.id: nameless(n.value) for n in inside if isinstance(n, ast.Assign)
                 for t in n.targets if isinstance(t, ast.Name) and nameless(n.value) is not None}
        for n in inside:
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.args
                    and n.func.attr in ("value", "setValue", "remove", "contains")):
                which = nameless(n.func.value)
                which = named.get(getattr(n.func.value, "id", "")) if which is None else which
                if which is not None:
                    found.append((which, key(n.args[0])))
    return found


def test_every_setting_lives_in_one_file():
    root = Path(__file__).resolve().parent.parent
    used = [k for p in [root / "app.py", *(p for d in ("ui", "modules", "workers") for p in (root / d).rglob("*.py"))]
            for k in _keys_of(p)]
    without_a_name, with_a_name = ({k for nameless, k in used if nameless is x} for x in (True, False))
    assert len(with_a_name) > 150, "the reader above no longer understands the code"
    assert without_a_name == SMALL_LETTERS
    assert not without_a_name & with_a_name


def test_a_source_that_is_logged_is_read_from_the_file_it_was_stored_in(settings):
    """The way app.py names the app. On Windows and macOS this passed before, too."""
    from ui.pages.log_hub_page import LogHubPage
    app = QApplication.instance()
    app.setOrganizationName("netsentinel"), app.setApplicationName("NetSentinel")
    try:
        page = LogHubPage()
        assert not page._toggle_btns["modem"].isChecked()
        settings.setValue("logging/modem_enabled", True)      # the box on the Network Logger page
        assert LogHubPage()._toggle_btns["modem"].isChecked()
    finally:
        settings.remove("logging")
