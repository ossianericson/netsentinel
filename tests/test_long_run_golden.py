"""Golden tests from Phases F5 and F6 (session 27): hours of random clicking, and a review of
everything changed since v2.8.0. Each test here failed on the code before the session."""
from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _run(code: str) -> str:
    """In a process of its own: what these tests are about aborts Python."""
    import os
    done = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code)], cwd=ROOT, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=120,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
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
    """Instead of scapy's sr(): port 80 is open, the rest closed. Counts what is sent."""
    from scapy.all import IP, TCP

    def sr(packets, **_k):
        packets = list(packets)
        sent.append(len(packets))
        if stop is not None and len(sent) == after:
            stop.set()
        return [(p, IP() / TCP(sport=p[TCP].dport, flags="SA" if p[TCP].dport == 80 else "RA"))
                for p in packets], []
    return sr


def test_stop_stops_a_full_range_port_scan(monkeypatch):
    """Stop did nothing: all 65,535 packets went out in one call of up to 22 minutes."""
    import threading
    import modules.syn_scanner as syn
    stop, sent = threading.Event(), []
    monkeypatch.setattr("scapy.all.sr", _answers(sent, stop, after=3))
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
    monkeypatch.setattr("scapy.all.sr", _answers(sent))
    monkeypatch.setattr(syn, "_grab_banners", lambda *a, **k: None)
    result = syn.syn_scan("127.0.0.1", rate_pps=500)
    assert sent == [len(syn.TOP_1000_PORTS)]
    assert result.total_probed == sent[0] and "Stopped" not in result.plain_verdict


def test_a_capture_stopped_while_it_opens_really_stops(monkeypatch):
    """Start and Stop within a second, or a page left at once: scapy does not hear a stop while
    it opens the adapter. The capture ran on, unseen, until the app was closed."""
    import threading
    import time
    pytest.importorskip("scapy")
    from scapy.all import conf
    from scapy.supersocket import SuperSocket
    from modules.app_traffic_classifier import AppTrafficSniffer
    from modules.bandwidth_monitor import BandwidthSniffer
    from modules.iot_baseline import IoTMonitor
    from modules.live_protocol_feed import LiveProtocolFeed

    class SlowAdapter(SuperSocket):
        def __init__(self, *_a, **_k):
            time.sleep(.3)

        @staticmethod
        def select(sockets, remain=None):
            time.sleep(.01)
            return []

        def close(self):
            pass
    monkeypatch.setattr(conf, "L2listen", SlowAdapter)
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
