"""Tests for workers/net_helper_worker.py (RULE-T2): waiting for a password, off the GUI thread."""
from __future__ import annotations

import threading

import pytest

pytest.importorskip("PyQt6")

from modules import net_helper as nh  # noqa: E402
from workers.net_helper_worker import NetHelperWorker  # noqa: E402


def _end(w, qt_app):
    for _ in range(3):
        qt_app.processEvents()
    w.deleteLater()
    qt_app.processEvents()


def test_it_tells_what_came_of_it(qt_app, monkeypatch):
    monkeypatch.setattr(nh, "connect", lambda: nh.READY)
    said: list = []
    w = NetHelperWorker()
    w.answered.connect(said.append)
    w.start()
    assert w.wait(3000) and not w.isRunning()
    qt_app.processEvents()
    assert said == [nh.READY]
    _end(w, qt_app)


def test_closing_the_app_closes_the_password_window(qt_app, monkeypatch):
    closed = threading.Event()
    monkeypatch.setattr(nh, "connect", lambda: closed.wait(20) and nh.ASK_PASSWORD)
    monkeypatch.setattr(nh, "close", closed.set)
    w = NetHelperWorker()
    w.start()
    assert not w.wait(200)
    w.stop()
    assert w.wait(3000)
    _end(w, qt_app)
