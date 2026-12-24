"""Golden tests from Phases F5 and F6 (session 27): a worker that is deleted while its thread
still runs ends the whole app, and one that was cancelled answered the next run.
Each test here failed on the code before the session."""
from __future__ import annotations

from tests.test_long_run_golden import _SLOW, _run


def test_refresh_during_a_refresh_on_availability_history():
    """The end of the first refresh, still in the queue, deleted the worker the click had started."""
    assert _run(_SLOW + """
    import ui.pages.history_page as hp
    runs = []
    def slow(self): runs.append(1); time.sleep(.4); return {"hosts": []}
    hp._HistoryRefreshWorker._fetch = slow
    page = hp.HistoryPage(store=object()); page.show(); turn(.1)
    page._refresh()                       # while the first runs: it waits its turn
    time.sleep(.6)                        # that one has ended, its signal is still in the queue
    page._refresh()                       # the click
    turn(1.5)
    print("alive", len(runs), page._refresh_pending)
    """).startswith("exit 0: alive 2 False")


_OWN_FINISHED = """
    from PyQt6.QtCore import pyqtSignal
    class Slow(QThread):
        progress = pyqtSignal(int, str); watch_round = pyqtSignal(object)
        finished = pyqtSignal(object)     # its own, sent while the thread still runs
        made, takes = [], .4
        def __init__(self, *a, parent=None, **k):
            super().__init__(parent); self.halt = False; self.made.append(self)
        def stop(self): self.halt = True
        def run(self):
            time.sleep(self.takes)
            self.finished.emit(None if self.halt else self); time.sleep(.3)
"""


def test_verify_this_fix_lets_its_thread_end():
    """About one check in 30 to 300 ended the app, depending on how busy the PC was."""
    assert _run(_SLOW + _OWN_FINISHED + """
    from PyQt6.QtWidgets import QLabel, QPushButton
    import workers.diagnosis_worker as dw
    from ui.pages.diagnosis_page import DiagnosisPage
    from ui.shutdown import collect_dashboard_workers
    dw.DiagnosisWorker = Slow
    page, button, label = DiagnosisPage(), QPushButton(), QLabel()
    page._run_verify("dns", button, label)
    waiting = len(collect_dashboard_workers(object()))       # closing the app waits for it
    turn(1.2)
    print("alive", waiting, button.isEnabled(), label.text(),
          len(collect_dashboard_workers(object())), page.findChildren(Slow))
    """).startswith("exit 0: alive 1 True ✓ Fixed! 0 []")


def test_a_service_that_goes_down_does_not_end_the_app():
    """The follow-up check that explains why was deleted in the same way."""
    assert _run(_SLOW + """
    from types import SimpleNamespace as NS
    from unittest.mock import MagicMock
    from PyQt6.QtCore import pyqtSignal
    import app as app_module
    import workers.service_diagnostics_worker as sdw
    class Slow(QThread):
        result_ready = pyqtSignal(object); error = pyqtSignal(str)
        def __init__(self, custom_host): super().__init__()
        def run(self):
            self.result_ready.emit(NS(failure_layer="tcp")); time.sleep(.3)
    sdw.ServiceDiagnosticsWorker = Slow
    import PyQt6.QtCore as core
    core.QTimer = MagicMock()
    window, service, alerts = MagicMock(), MagicMock(), MagicMock()
    window._cert_page._load_targets.return_value = []
    window._service_page._load_targets.return_value = []
    app_module._wire_monitoring(window, MagicMock(), MagicMock(), service, alerts,
                                MagicMock(), MagicMock())
    alerts.evaluate_service_checks.return_value = [NS(
        rule_type="SERVICE_DOWN", rule_name="Service down", host="nas.lan:443",
        is_resolution=False)]
    for call in service.check_done.connect.call_args_list:
        call.args[0]([])
    turn(1.0)
    shown = [c.args[0] for c in window._surface_alert_in_app.call_args_list]
    print("alive", len(shown), shown[-1].cta_page)
    """).startswith("exit 0: alive 2 Service Diagnostics")


def test_a_cancelled_diagnosis_leaves_the_next_one_alone():
    """Cancel, another symptom, Run: the old one ended some seconds later and took the new
    one with it, back to the start page. Cancel itself froze the app for up to 3 seconds."""
    assert _run(_SLOW + _OWN_FINISHED + """
    import workers.diagnosis_worker as dw
    from ui.pages.diagnosis_page import DiagnosisPage, _IDLE, _RUNNING
    dw.DiagnosisWorker = Slow
    page = DiagnosisPage()
    page._start(); turn(.1)
    begun = time.monotonic(); page._cancel(); froze = time.monotonic() - begun > .2
    assert page._stack.currentIndex() == _IDLE
    Slow.takes = 5                        # the second is still busy when the first has ended
    page._start(); until(Slow.made[0].isFinished); turn(.1)
    print("alive", froze, page._stack.currentIndex() == _RUNNING, Slow.made[1].halt)
    until(Slow.made[1].isFinished)
    """).startswith("exit 0: alive False True False")


def test_a_lab_check_left_behind_does_not_answer_the_next_exercise():
    assert _run(_SLOW + """
    import ui.pages.lab_mode_page as lab
    def run(self):
        time.sleep(.4)
        self.finished.emit({"ok": True, "findings": [], "summary": self._scan_type}); time.sleep(.2)
    lab._LabScanWorker.run = run
    page = lab.LabModePage(store=None)
    steps = [next(s for s in x.steps if s.scan_type) for x in lab.SCENARIOS]
    first, second = [x for x, s in zip(lab.SCENARIOS, steps) if x.steps[0] is s][:2]
    page._start_scenario(first); page._run_check(); turn(.1)
    begun = time.monotonic(); page._go_picker(); froze = time.monotonic() - begun > .2
    page._start_scenario(second); turn(.6)          # nobody has pressed Run Check here
    print("alive", froze, len(page._step_findings), page._next_btn.isEnabled())
    page._run_check(); turn(1.0)
    print(len(page._step_findings), page._next_btn.isEnabled())
    """).startswith("exit 0: alive False 0 False\n1 True")


def test_a_stopped_trace_adds_no_hops_to_the_next_target():
    """Stop, another address, Start: the last round of the old trace landed in the new table."""
    assert _run(_SLOW + """
    import workers.scan_worker as sw
    from ui.tabs_diag_extra import _DiagExtraTabsMixin
    from PyQt6.QtWidgets import QLabel, QLineEdit, QPushButton, QTableWidget, QWidget
    class Slow(sw.MTRWorker):
        def run(self):
            while True:
                time.sleep(.3)
                self.hop_result.emit(1, self.target, 1.0); self.cycle_done.emit(1)
                if self._stop.is_set(): return
    sw.MTRWorker = Slow
    class Page(_DiagExtraTabsMixin, QWidget):
        def _record_recent_action(self, **k): pass
    page = Page(); page._mtr_worker = None; page._btn_mtr = QPushButton()
    page._mtr_status = QLabel(); page._mtr_table = QTableWidget(0, 6)
    page._mtr_target = QLineEdit("9.9.9.9"); page._toggle_mtr(); turn(.1)
    page._toggle_mtr()
    page._mtr_target.setText("1.1.1.1"); page._toggle_mtr(); turn(.8)
    page._toggle_mtr(); turn(.6)
    print("alive", page._mtr_table.item(0, 1).text())
    """).startswith("exit 0: alive 1.1.1.1")


def test_one_location_database_download_at_a_time():
    """Both buttons wrote the same temporary file: two at once left a file nothing could read."""
    assert _run(_SLOW + """
    import ui.pages.geo_map_page as geo
    asked = []
    def slow(url, on_progress=None): asked.append(url); time.sleep(.4); return "x.mmdb"
    geo.download_db_permalink = slow
    page = geo.GeoMapPage()
    page._permalink_edit.setText("https://download.maxmind.com/a")
    page._on_quick_download(); turn(.1)
    page._on_download_db(); page._on_quick_download(); turn(.8)
    first = len(asked)
    page._on_download_db(); turn(.8)      # and after the first has ended it works again
    print("alive", first, len(asked), page._btn_dl.isEnabled(), page._btn_quick_dl.isEnabled())
    """).startswith("exit 0: alive 1 2 True True")
