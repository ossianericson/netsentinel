"""Golden tests from Phases F5 and F6 (session 27): hours of random clicking, and a review of
everything changed since v2.8.0. Each test here failed on the code before the session."""
from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from nethelper.adapter import Adapter
from tests._frames import RST_ACK, SYN_ACK, network_says

ROOT = Path(__file__).resolve().parent.parent


def _run(code: str) -> str:
    """In a process of its own: what these tests are about aborts Python."""
    import os
    done = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code)], cwd=ROOT, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=120,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONIOENCODING": "utf-8"})
    return f"exit {done.returncode}: {done.stdout.strip()} {done.stderr.strip()[-300:]}"


_SLOW = """
    import time
    from PyQt6.QtCore import QThread
    from PyQt6.QtWidgets import QApplication, QDialog
    app = QApplication([])
    def turn(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents(); app.sendPostedEvents(None, 52); time.sleep(.01)
    def until(state):                     # what must happen, however busy the machine is
        end = time.monotonic() + 60
        while not state() and time.monotonic() < end: turn(.02)
"""


def test_a_running_thread_survives_its_page_and_its_dialog():
    """"QThread: Destroyed while thread is still running" ends the whole app without a word."""
    assert _run(_SLOW + """
    from workers.base_worker import keep_until_finished, _running
    class Slow(QThread):
        def run(self): time.sleep(.4)
    dlg = QDialog()
    a = Slow(dlg); keep_until_finished(a); a.start()      # its dialog is closed and deleted
    b = Slow(); keep_until_finished(b); b.start()         # replaced by the next click
    from ui.shutdown import collect_dashboard_workers
    assert len(collect_dashboard_workers(object())) == 2  # and closing the app waits for them
    dlg.deleteLater(); b = None
    turn(1.2)
    print("alive", len(_running))
    """).startswith("exit 0: alive 0")


def test_the_plugin_window_can_be_closed_while_it_loads():
    """Get Plugins, Refresh, Close, on a slow connection: the app was gone."""
    assert _run(_SLOW + """
    import modules.plugin_registry as reg
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QPushButton, QTableWidget
    from ui.tabs_recon import _ReconTabsMixin
    def slow(url, timeout=0): time.sleep(.6); return []
    reg.fetch_registry = slow
    page = _ReconTabsMixin(); page._plugin_list_table = QTableWidget()
    def refresh_and_close():
        dlg = QApplication.activeModalWidget()
        button = next(b for b in dlg.findChildren(QPushButton) if "Refresh" in b.text())
        button.click(); button.click(); dlg.close()
    QTimer.singleShot(50, refresh_and_close)
    page._browse_community_plugins()
    turn(1.5)
    print("alive")
    """).startswith("exit 0: alive")


def test_a_second_port_scan_shows_only_its_own_result():
    """Scan pressed twice, or "Port scan" on another device while one runs: the ports of the
    first device were shown for the second."""
    assert _run(_SLOW + """
    import workers.scan_worker as sw
    from ui.tabs_diag_extra import _DiagExtraTabsMixin
    from PyQt6.QtWidgets import QTableWidget
    shown = []
    class Slow(sw.PortScanWorker):
        def run(self): time.sleep(.4); self.result.emit(self.host)
    sw.PortScanWorker = Slow
    class Page(_DiagExtraTabsMixin):
        _ps_table = None
        def _record_recent_action(self, **k): pass
        def _nav_rail_go_to(self, label): pass
        def _on_port_scan_result(self, data): shown.append(data)
    page = Page(); page._ps_table = QTableWidget()
    page._run_port_scan("192.168.68.20"); turn(.1)
    page._run_port_scan("192.168.68.21"); turn(1.2)
    print("alive", shown)
    """).startswith("exit 0: alive ['192.168.68.21']")


def test_a_scan_without_a_network_reports_no_departures(monkeypatch, qt_app):
    """After a night asleep every device counts as absent for hours; a scan before the Wi-Fi was
    back wrote "left" for all of them."""
    import modules.rogue_device as rogue
    import modules.utils as utils
    from ui.scan_wiring import ScanResultMixin
    from workers.scan_worker import Module1Worker
    asked: list = []
    page = NS(_store=object(), _device_tracker=NS(
        set_evidence=lambda e: None, process_scan=lambda devices, known=None: asked.append(devices)))
    monkeypatch.setattr(rogue, "scan", lambda *a, **k: {"devices": []})
    for address, expected in (("127.0.0.1", 0), ("192.168.68.10", 1)):    # on a network it counts
        monkeypatch.setattr(utils, "get_local_ip", lambda: address)
        worker, results = Module1Worker(Path("offenders.json")), []
        worker.result.connect(results.append)
        worker.run()
        ScanResultMixin._m1_track_devices(page, results[0])
        assert len(asked) == expected


def _answers(sent: list, stop=None, after: int = 0):
    """Instead of the network: port 80 is open, the rest closed. Counts what is sent."""
    from nethelper.ops import ports_from
    says = network_says(lambda port: SYN_ACK if port == 80 else RST_ACK)

    def ask(op, **args):
        sent.append(len(ports_from(args["ports"])))
        if stop is not None and len(sent) == after:
            stop.set()
        return says(op, **args)
    return ask


def test_stop_stops_a_full_range_port_scan(monkeypatch):
    """Stop did nothing: all 65,535 packets went out in one call of up to 22 minutes."""
    import threading
    import modules.syn_scanner as syn
    stop, sent = threading.Event(), []
    monkeypatch.setattr(syn, "ask", _answers(sent, stop, after=3))
    monkeypatch.setattr(syn, "_grab_banners", lambda *a, **k: None)
    said: list = []
    result = syn.syn_scan("127.0.0.1", ports=list(range(1, 65536)), rate_pps=150,
                          stop_event=stop, progress_cb=said.append)
    assert len(sent) == 3 and sum(sent) <= 150 * 5 * 3          # at most seconds after the click
    assert result.ports == list(range(1, sum(sent) + 1)) and result.total_probed == sum(sent)
    assert [p.port for p in result.open_ports] == [80]          # what was found so far is kept
    assert f"Stopped after {sum(sent):,} of 65,535 ports" in result.plain_verdict
    assert not result.not_testable
    assert any("600 of 65,535" in line for line in said), said


def test_the_usual_port_scan_is_sent_as_before(monkeypatch):
    import modules.syn_scanner as syn
    sent: list = []
    monkeypatch.setattr(syn, "ask", _answers(sent))
    monkeypatch.setattr(syn, "_grab_banners", lambda *a, **k: None)
    result = syn.syn_scan("127.0.0.1", rate_pps=500)
    assert sent == [len(syn.TOP_1000_PORTS)]
    assert result.total_probed == sent[0] and "Stopped" not in result.plain_verdict


def test_a_capture_stopped_while_it_opens_really_stops(monkeypatch):
    """Start and Stop within a second, or a page left at once: scapy did not hear a stop while
    it opened the adapter. The capture ran on, unseen, until the app was closed."""
    import threading
    import time
    from modules import capture as the_door
    from modules.app_traffic_classifier import AppTrafficSniffer
    from modules.bandwidth_monitor import BandwidthSniffer
    from modules.iot_baseline import IoTMonitor
    from modules.live_protocol_feed import LiveProtocolFeed

    class SlowAdapter:
        def __init__(self, *_a, **_k):
            time.sleep(.3)

        def read(self, wait_s):
            time.sleep(.01)
            return []

        def lost(self):
            return 0

        def close(self):
            pass
    monkeypatch.setattr(the_door.net_helper, "in_use", lambda: False)
    monkeypatch.setattr(the_door.ops.link, "FrameSocket", SlowAdapter)
    monkeypatch.setattr(the_door.ops.link, "adapters", lambda: [
        Adapter("eth0", "02:00:00:00:00:01", "192.168.1.9", 24, True)])
    iot = IoTMonitor.__new__(IoTMonitor)
    iot._stop, iot._baselines, iot._duration = threading.Event(), {"x": 1}, 0
    iot._sniffer, iot._on_error = None, print
    for capture in (BandwidthSniffer(), AppTrafficSniffer(), iot,
                    LiveProtocolFeed("ARP", on_event=print, on_error=print)):
        capture.start()
        time.sleep(.05)
        capture.stop()
        capture._sniffer.thread.join(timeout=1)
        assert not capture._sniffer.thread.is_alive(), type(capture).__name__


def test_a_stop_before_the_first_line_of_a_worker_counts(qt_app):
    """run() took the stop back, and the worker ran until the app was closed."""
    import sys
    from workers.base_worker import BaseWorker

    class Endless(BaseWorker):
        def work(self):
            while not self._should_stop():
                self.msleep(5)
    worker, interval = Endless(), sys.getswitchinterval()
    sys.setswitchinterval(5)            # the new thread waits for its turn until wait() below
    try:
        worker.start()
        worker.stop()
        ended = worker.wait(1000)
    finally:
        sys.setswitchinterval(interval)
    if not ended:
        worker.stop()
        worker.wait(1000)
    assert ended
    worker.start()                      # and it can be started again
    assert not worker.wait(50)
    worker.stop()
    assert worker.wait(1000)


def test_a_stop_during_the_imports_of_a_worker_counts(qt_app, monkeypatch):
    """These first load a library, Flask for half a second, and only then set "I am running"."""
    from workers.iface_bw_worker import IfaceBwPoller
    from workers.process_worker import ConnectionPollerWorker
    from workers.rest_api_worker import RestApiWorker
    monkeypatch.setattr("modules.process_monitor.snapshot", lambda **_k: [])
    served: list = []
    monkeypatch.setattr(RestApiWorker, "_serve_once", lambda self: served.append(1))
    for worker in (IfaceBwPoller(), ConnectionPollerWorker(), RestApiWorker(store=None)):
        for _ in range(3):
            worker.start()
            worker.stop()
            ended = worker.wait(3000)
            worker.stop()
            worker.wait(3000)
            assert ended, type(worker).__name__
    assert not served                   # nor does the REST API begin to answer


def test_many_changes_do_not_freeze_the_page(tmp_path, qt_app, monkeypatch, store_setting):
    """Inventory Changes with 3,000 rows, a month in a home full of phones, froze the app for half
    a minute, at every refresh: each row that was added moved the dot of every row below it."""
    import time

    from modules.metric_store import MetricStore
    from ui.pages.inventory_page import InventoryPage
    store = MetricStore(db_path=tmp_path / "t.db")
    now = int(time.time())
    for n in range(30):
        mac = f"aa:bb:cc:00:00:{n % 3:02x}"
        store.record_device_event(f"10.0.0.{n % 3}", ("UP", "DOWN")[n % 2], mac=mac, ts=now - n)
        store.upsert_known_device(mac, ip=f"10.0.0.{n % 3}")
    store_setting("inventory/event_types", "UP,DOWN")      # the user ticked these boxes
    page = InventoryPage(store)
    try:
        monkeypatch.setattr(page, "isVisible", lambda: True)
        page._table.insertRow = lambda *_: pytest.fail("one row at a time")
        page._refresh()
        assert page._table.rowCount() == 30
        assert {page._table.item(r, 4).text() for r in range(30)} == {
            "aa:bb:cc:00:00:00", "aa:bb:cc:00:00:01", "aa:bb:cc:00:00:02"}
        assert all(page._table.cellWidget(r, 0) for r in range(30))

        store.update_device_ha_info("aa:bb:cc:00:00:01", tags="kids")     # the filter leaves no empty rows
        page._active_tags = {"kids"}
        page._refresh()
        assert page._table.rowCount() == 10 == len(page._rows)
        assert {page._table.item(r, 4).text() for r in range(10)} == {"aa:bb:cc:00:00:01"}
    finally:
        page.deleteLater()
        store.close()


def test_a_second_service_check_does_not_wait_for_the_first(qt_app, monkeypatch):
    """Re-run probe while a probe runs: the window stood still for 3 seconds, waiting for a check
    that cannot be interrupted."""
    import threading
    import time

    import workers.service_diagnostics_worker as sdw
    from ui.pages.service_diagnostics_page import ServiceDiagnosticsPage
    answer, asked, shown = threading.Event(), [], []

    class _Engine:
        def run(self, service_id, traceroute=False):
            asked.append(len(asked) + 1)
            mine = asked[-1]
            answer.wait(20)
            return mine

    monkeypatch.setattr(sdw, "DiagnosticEngine", _Engine)
    monkeypatch.setattr(ServiceDiagnosticsPage, "_on_result", lambda _page, r: shown.append(r))

    def turn_until(done):
        limit = time.monotonic() + 20
        while not done() and time.monotonic() < limit:
            qt_app.processEvents()
            time.sleep(0.01)
        assert done()

    page = ServiceDiagnosticsPage()
    try:
        page._on_run_clicked()
        turn_until(lambda: asked == [1])
        began = time.monotonic()
        page._on_run_clicked()
        assert time.monotonic() - began < 2
        turn_until(lambda: asked == [1, 2])
        answer.set()
        turn_until(lambda: shown)
        assert shown == [2]                    # and the first one's answer is not shown as the second's
    finally:
        answer.set()
        assert page._worker.wait(20_000)
        page.deleteLater()


def test_a_list_of_changes_that_did_not_change_is_left_alone(tmp_path, qt_app, monkeypatch, store_setting):
    """Every 15 seconds Inventory Changes filled its table again: seconds of work for a long list,
    back to the top of it, and the details the user had just opened were closed."""
    import time

    from modules.metric_store import MetricStore
    from ui import styles
    from ui.pages.inventory_page import InventoryPage
    store = MetricStore(db_path=tmp_path / "t.db")
    now = int(time.time())
    for n in range(80):
        store.record_device_event("10.0.0.5", ("UP", "DOWN")[n % 2], mac="aa:bb:cc:00:00:05", ts=now - n)
    store.upsert_known_device("aa:bb:cc:00:00:05", ip="10.0.0.5")
    store_setting("inventory/event_types", "UP,DOWN")      # the user ticked these boxes
    page = InventoryPage(store)
    try:
        monkeypatch.setattr(page, "isVisible", lambda: True)
        page._refresh()
        first = page._table.item(40, 1)
        page._table.setCurrentCell(40, 1)

        def filled_again():
            page._refresh()
            return page._table.currentRow() != 40 or page._table.item(40, 1) is not first

        assert not filled_again()

        # and whatever the table shows does bring it up to date
        store.update_device_ha_info("aa:bb:cc:00:00:05", custom_name="Printer")
        page._refresh()
        assert page._table.item(0, 3).text() == "Printer"
        store.record_alert_fired("Host Down", "10.0.0.5", "CRITICAL", "m", ts=now)
        page._refresh()
        assert page._table.cellWidget(0, 0).toolTip()
        store.record_device_event("10.0.0.5", "DOWN", mac="aa:bb:cc:00:00:05", ts=now + 1)
        page._refresh()
        assert page._table.rowCount() == 81
        first, _ = page._table.item(40, 1), page._table.setCurrentCell(40, 1)
        monkeypatch.setattr(styles, "TEXT_PRIMARY", "#123456")      # another theme
        assert filled_again()
        page._toggle_type("DOWN", False)
        assert page._table.rowCount() == 40
    finally:
        page.deleteLater()
        store.close()


def test_the_uptime_page_does_not_add_up_a_month_while_it_is_closed(tmp_path, qt_app):
    """After every check, once a minute: a second of standstill in a home with 30 devices."""
    from modules.metric_store import MetricStore
    from ui.pages.uptime_page import UptimePage
    store = MetricStore(db_path=tmp_path / "t.db")
    page = UptimePage(store=store)
    asked = []
    store.query_uptime_table = lambda *a, **k: asked.append(1) or []
    try:
        page.on_cycle_done({})
        assert not asked
        page.show()
        assert asked == [1]                 # opened: up to date
        page.on_cycle_done({})
        assert asked == [1, 1]              # and kept up to date while it is open
        page.hide()
        page.on_cycle_done({})
        assert asked == [1, 1]
    finally:
        page.deleteLater()
        store.close()


def test_the_internet_check_every_30_seconds_leaves_nothing_behind(qt_app, monkeypatch):
    """Each check made a new thread object, and a new class for it, and the window kept them all:
    20,000 a week in an app that only sits in the tray."""
    import time

    from PyQt6.QtCore import QObject, QThread

    from modules import internet_state
    from ui.dashboard import Dashboard

    class _Window(QObject):
        _check_lan_connectivity = Dashboard._check_lan_connectivity

        def __init__(self):
            super().__init__()
            self._lan_check_worker, self._internet = None, internet_state.InternetState()
            self.waits, self.told, self.answers = [], [], 0
            self._lan_check_timer = NS(start=self.waits.append)

        def _on_lan_probe(self, check):
            Dashboard._on_lan_probe(self, check)
            self.answers += 1

        def _internet_changed(self):
            self.told.append(self._internet.now)

    online = []
    monkeypatch.setattr(internet_state, "check_internet",
                        lambda: internet_state.InternetCheck(works=bool(online)))
    window = _Window()

    def check():
        window._check_lan_connectivity()
        worker = window._lan_check_worker
        assert worker.wait(20_000)
        limit, before = time.monotonic() + 5, window.answers
        while window.answers == before and time.monotonic() < limit:
            qt_app.processEvents()

    for _ in range(4):
        check()
    assert window.answers == 4 and window.told == ["down"]      # from the second miss on, once
    assert window.waits == [5000, 30_000, 30_000, 30_000], "a first miss is asked again at once"
    online.append(1)
    check()
    assert window.told == ["down", "up"] and window.waits[-1] == 30_000
    assert len(window.findChildren(QThread)) == 1
