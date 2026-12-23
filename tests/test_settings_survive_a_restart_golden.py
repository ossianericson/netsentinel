"""What the user sets is still set after the next start (trust work, session 27).

Found by changing every control in the app, starting it again and comparing. Three faults of
v2.8.0: the hour of the daily briefing and the time of the weekly digest went back to the default
at every start, and "Apply Settings" of the automatic reports lasted until the app was closed. The
fourth, the AbuseIPDB key that a start deleted, is in ``test_refused_secrets_golden.py``.
"""
from __future__ import annotations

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
