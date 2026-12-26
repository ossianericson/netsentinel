"""The network log keeps what it measured (2.9.3).

"It writes down what your network does while you do something else." Until 2.9.2 one look at the
log in Excel ended it: Excel lets nobody write to a file that it shows, the first row that could
not be written ended the logger's thread, and the window went on saying that it runs. The same
happened with a full disk, or a folder that somebody had tidied away.
"""
from __future__ import annotations

import csv
import itertools
import sys
import threading
import time
from pathlib import Path

import pytest

from modules import network_logger as nl
from modules.network_log_writer import load_log_file
from tests._locked_file import open_in_excel


@pytest.fixture
def pings(monkeypatch):
    """Every ping gets an answer of its own (1.0, 2.0, 3.0 ms …), so each row can be told from the others."""
    numbers = itertools.count(1)
    monkeypatch.setattr(nl, "_ping_once", lambda _host: float(next(numbers)))
    monkeypatch.setattr(nl, "_dns_latency_system", lambda domain=None: 12.0)


class _Log:
    """A logger at work, and everything it measured."""

    def __init__(self, path: Path, **options):
        self.measured: list[float] = []
        self.said: list = []
        self.logger = nl.NetworkLogger(interval_s=0.01, targets=["8.8.8.8", "1.1.1.1"], log_path=path, **options)

    def __enter__(self):
        extra = {"on_state": self.said.append} if hasattr(nl, "LogState") else {}
        self.logger.start(on_entry=lambda entry: self.measured.append(entry.rtt_ms), **extra)
        return self

    def __exit__(self, *_exc):
        self.logger.stop()

    def measures(self, more: int) -> None:
        """Wait until so many more pings were made."""
        goal = len(self.measured) + more
        assert _soon(lambda: len(self.measured) >= goal), "the logger does not measure any more"


def _soon(true, seconds: float = 10.0) -> bool:
    end = time.monotonic() + seconds
    while not true():
        if time.monotonic() > end:
            return False
        time.sleep(0.005)
    return True


def _rows(*paths: Path) -> list[float]:
    """The pings in these files, as somebody finds them who opens the files."""
    found: list[float] = []
    for path in paths:
        with open(path, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        assert rows[0] == ["timestamp", "host", "rtt_ms", "status"], path
        assert all(len(row) == 4 for row in rows), path
        found += [float(row[2]) for row in rows[1:]]
    return found


def test_a_look_at_the_log_in_excel_costs_no_record(pings, tmp_path):
    path = tmp_path / "netlog_1.csv"
    with _Log(path) as log:
        log.measures(4)
        with open_in_excel(path):
            log.measures(6)
            assert log.logger.is_running()
        log.measures(2)
        assert _soon(lambda: len(_rows(path)) >= 12)
    assert _rows(path) == log.measured
    assert list(tmp_path.iterdir()) == [path], "a short look needs no second file"


def test_when_excel_keeps_it_the_log_goes_on_in_a_new_file_beside_it(pings, tmp_path, monkeypatch):
    monkeypatch.setattr(nl, "NEW_FILE_AFTER_S", 0.05)
    path = tmp_path / "netlog_1.csv"
    with _Log(path) as log:
        log.measures(4)
        with open_in_excel(path):
            assert _soon(lambda: len(list(tmp_path.iterdir())) == 2)
            log.measures(4)
        log.measures(4)
    second = log.logger.log_file
    assert second != path and second.parent == tmp_path
    assert _rows(path, second) == log.measured
    moved = [state for state in log.said if state.left]
    assert [(state.left, state.path, state.waiting) for state in moved] == [(path, second, 0)]


def test_closing_the_app_while_excel_shows_the_log_keeps_the_rest(pings, tmp_path):
    path = tmp_path / "netlog_1.csv"
    with open_in_excel_later(path) as lock:
        with _Log(path) as log:
            log.measures(4)
            lock()
            log.measures(4)
    others = [p for p in tmp_path.iterdir() if p != path]
    assert len(others) == 1
    assert _rows(path, *others) == log.measured


class open_in_excel_later:
    """Open it in the middle, and close it only after the logger has stopped."""

    def __init__(self, path: Path):
        self._held = open_in_excel(path)
        self._open = False

    def __enter__(self):
        return self.open

    def open(self) -> None:
        self._held.__enter__()
        self._open = True

    def __exit__(self, *exc):
        if self._open:
            self._held.__exit__(*exc)


def test_a_log_that_was_tidied_away_begins_again_and_can_be_read(pings, tmp_path):
    folder = tmp_path / "logs"
    folder.mkdir()
    path = folder / "netlog_1.csv"
    with _Log(path) as log:
        log.measures(4)
        for _ in range(100):            # Windows deletes nothing that is open at that moment
            try:
                path.unlink()
                folder.rmdir()
                break
            except OSError:
                time.sleep(0.005)
        log.measures(8)
    assert load_log_file(path).total_pings >= 6, "without its header the file means nothing to anybody"
    assert _rows(path) == log.measured[-len(_rows(path)):]


@pytest.mark.skipif(sys.platform == "win32", reason="the limit that plays the full disk is POSIX only")
def test_a_full_disk_cuts_no_row_in_half_and_the_log_goes_on(pings, tmp_path):
    import resource
    path = tmp_path / "netlog_1.csv"
    before = resource.getrlimit(resource.RLIMIT_FSIZE)
    with _Log(path) as log:
        log.measures(4)
        assert _soon(lambda: path.stat().st_size > 100)
        resource.setrlimit(resource.RLIMIT_FSIZE, (path.stat().st_size + 60, before[1]))
        try:
            log.measures(8)
        finally:
            resource.setrlimit(resource.RLIMIT_FSIZE, before)
        log.measures(2)
    assert _rows(path) == log.measured


def test_a_new_file_that_cannot_be_made_leaves_the_log_in_the_old_one(pings, tmp_path, monkeypatch):
    """Every twelve hours a new file starts. Without one, the thread ended here too."""
    path = tmp_path / "netlog_1.csv"
    with _Log(path, rotation_hours=12) as log:
        log.measures(2)
        blocked = tmp_path / "no_folder_but_a_file"
        blocked.write_text("")
        monkeypatch.setattr(nl, "_log_path_for_session", lambda *_folder: blocked / "netlog_2.csv")
        log.logger._file_start_time -= 13 * 3600
        log.measures(6)
        assert log.logger.is_running() and log.logger.log_file == path
    assert _rows(path) == log.measured


def test_one_round_that_goes_wrong_is_not_the_end(pings, tmp_path, monkeypatch):
    path = tmp_path / "netlog_1.csv"
    answers = iter([RuntimeError("can't start new thread")])

    def tcp(_hosts=None):
        for problem in answers:
            raise problem
        return True, 12.0, 0
    monkeypatch.setattr(nl, "_tcp_check", tcp)
    with _Log(path, enable_tcp=True) as log:
        log.measures(4)
        assert log.logger.is_running()


def test_a_logger_that_cannot_measure_says_so_and_goes_on_trying(pings, tmp_path, monkeypatch):
    """At night another program takes all the memory for a while: a few rounds are missing, not the night."""
    broken = threading.Event()

    def tcp(_hosts=None):
        if broken.is_set():
            raise RuntimeError("can't start new thread")
        return True, 12.0, 0
    monkeypatch.setattr(nl, "_tcp_check", tcp)
    with _Log(tmp_path / "netlog_1.csv", enable_tcp=True) as log:
        log.measures(4)
        assert not log.said
        broken.set()
        assert _soon(lambda: len(log.said) >= 3)
        assert log.logger.is_running() and all(state.not_recording for state in log.said[:3])
        assert log.said[0].text() == ("The last 2 rounds could not be measured. An unexpected error occurred. "
                                      "It keeps trying.")
        broken.clear()
        log.measures(4)
        assert not log.said[-1].not_recording
        assert "rounds are missing" in log.said[-1].text()


def test_a_second_start_goes_on_in_the_file(pings, tmp_path):
    """The background service has one file a day, and every start of it emptied that file."""
    path = tmp_path / "netlog_20261226.csv"
    measured = []
    for _start in range(3):
        with _Log(path) as log:
            log.measures(4)
        measured += log.measured
    assert _rows(path) == measured
    assert path.read_bytes().count(b"\xef\xbb\xbf") == 1 and list(tmp_path.iterdir()) == [path]


def test_a_start_with_other_columns_leaves_the_file_as_it_is(pings, tmp_path):
    path = tmp_path / "netlog_20261226.csv"
    with _Log(path) as before:
        before.measures(4)
    kept = path.read_bytes()
    with _Log(path, enable_dns=True) as log:
        log.measures(4)
    assert path.read_bytes() == kept
    second = log.logger.log_file
    assert second != path and second.parent == tmp_path and second.name.startswith("netlog_2")
    assert [e.rtt_ms for e in load_log_file(second).entries] == log.measured


def test_a_row_that_a_power_cut_left_half_written_does_not_spoil_the_next(pings, tmp_path):
    path = tmp_path / "netlog_20261226.csv"
    with _Log(path) as before:
        before.measures(4)
    with open(path, "ab") as f:
        f.write(b"2026-12-26T10:00:00,8.8.")
    with _Log(path) as log:
        log.measures(2)
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    assert lines.count("2026-12-26T10:00:00,8.8.") == 1
    assert [e.rtt_ms for e in load_log_file(path).entries if e.rtt_ms >= 0] == before.measured + log.measured


# ── What the window hears ────────────────────────────────────────────────────

def _worker(qt_app, tmp_path, monkeypatch):
    """The real worker of the window, as fast as the tests above."""
    from workers.scan_worker import LoggerWorker
    path = tmp_path / "netlog_1.csv"
    monkeypatch.setattr("modules.network_logger._log_path_for_session", lambda *_folder: path)
    worker = LoggerWorker(interval_s=0.01, targets=["8.8.8.8"], enable_tcp=True)
    return worker, path


def _until(qt_app, true, seconds: float = 10.0) -> bool:
    end = time.monotonic() + seconds
    while not true():
        if time.monotonic() > end:
            return False
        qt_app.processEvents()
        time.sleep(0.005)
    return True


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_the_window_is_told_when_the_logger_has_ended(qt_app, pings, tmp_path, monkeypatch):
    """It waited for the user to press Stop, whatever had happened to the thread that measures."""
    worker, _path = _worker(qt_app, tmp_path, monkeypatch)
    broken = threading.Event()

    def tcp(_hosts=None):
        if broken.is_set():
            raise SystemExit        # nothing the logger could go on after
        return True, 12.0, 0
    monkeypatch.setattr(nl, "_tcp_check", tcp)
    said: list[str] = []
    worker.error.connect(said.append)
    try:
        worker.start()
        assert _until(qt_app, lambda: worker.get_summary() is not None and worker.get_summary().total_pings > 2)
        broken.set()
        assert _until(qt_app, lambda: not worker.isRunning()), "it says that it runs, and nothing is measured"
        qt_app.processEvents()
        assert len(said) == 1
    finally:
        worker.stop_logger()
        worker.wait(3000)
        worker.deleteLater()
        for _ in range(3):
            qt_app.processEvents()
