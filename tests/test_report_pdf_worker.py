"""workers/report_pdf_worker.py — one report, one answer. The page and its button are tested in
tests/test_everyday_golden.py, the browser that prints in tests/test_report_pdf.py."""
from __future__ import annotations

import pytest

pytest.importorskip("PyQt6")

from modules import report_exporter  # noqa: E402
from modules.metric_store import MetricStore  # noqa: E402
from workers.report_pdf_worker import ReportPdfWorker  # noqa: E402


@pytest.mark.parametrize("problem", [None, OSError(28, "No space left on device")])
def test_it_answers_once_with_the_path_or_the_reason(problem, tmp_path, monkeypatch, qt_app):
    printed, answers = [], []

    def printer(path, html_content):
        printed.append((path, html_content))
        if problem:
            raise problem

    monkeypatch.setattr(report_exporter, "save_pdf_report", printer)
    store = MetricStore(db_path=tmp_path / "t.db")
    worker = ReportPdfWorker(store, str(tmp_path / "report.pdf"))
    worker.saved.connect(lambda path: answers.append(("saved", path)))
    worker.failed.connect(lambda exc: answers.append(("failed", exc)))
    worker.work()               # in this thread: only what it does, not when
    assert printed[0][0] == tmp_path / "report.pdf" and "Status Report" in printed[0][1]
    assert answers == [("failed", problem) if problem else ("saved", str(tmp_path / "report.pdf"))]
    store.close()
