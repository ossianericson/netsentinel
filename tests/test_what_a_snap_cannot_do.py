"""The sandbox of a snap closes three things. The pages say so in plain words, instead of a fault that is none."""
from __future__ import annotations

import subprocess

import pytest

from modules.app_paths import OUTSIDE_THE_SNAP

SNAP = "/snap/netsentinel/1"


def _closed(*_a, **_k):
    raise PermissionError(13, "Permission denied")


def test_wifi_networks(monkeypatch):
    """It said that this Linux has no NetworkManager, on a PC that has it."""
    from modules import wifi_scanner as m
    monkeypatch.setattr(m.platform, "system", lambda: "Linux")
    for refusal in (_closed, lambda *_a, **_k: (_ for _ in ()).throw(FileNotFoundError(2, "No such file", "nmcli"))):
        monkeypatch.setattr(m.subprocess, "check_output", refusal)
        monkeypatch.setattr(m, "snap", lambda: SNAP)
        said = m.scan().error
        assert OUTSIDE_THE_SNAP in said and "Install NetworkManager" not in said
        monkeypatch.setattr(m, "snap", lambda: None)
    assert "Install NetworkManager" in m.scan().error


def test_login_test(monkeypatch):
    """It started ssh all the same, and told of an unexpected error."""
    from modules import credentialed_scan as m
    monkeypatch.setattr(m, "snap", lambda: SNAP)
    monkeypatch.setattr(subprocess, "Popen", lambda *_a, **_k: pytest.fail("started ssh"))
    result = m.credentialed_ssh_scan("192.168.1.9", username="ann", key_path="/home/ann/key")
    assert OUTSIDE_THE_SNAP in result.error


def test_active_connections(qt_app, monkeypatch):
    """It told of an error of Windows, every five seconds anew."""
    from ui.pages import connections_page as m
    monkeypatch.setattr(m.ConnectionsPage, "_run_fw_worker", lambda *_a, **_k: None)
    monkeypatch.setattr("workers.process_worker.ConnectionSnapshotWorker", lambda *_a, **_k: pytest.fail("looked for them"))
    monkeypatch.setattr(m, "snap", lambda: SNAP)
    page = m.ConnectionsPage()
    try:
        said = page._status_lbl.text()
        assert OUTSIDE_THE_SNAP in said
        page._refresh()
        assert page._status_lbl.text() == said
        from PyQt6.QtWidgets import QPushButton
        assert "Start Monitoring" not in [b.text() for b in page.findChildren(QPushButton)], "it could never work"
    finally:
        page.deleteLater()
        qt_app.processEvents()


def test_on_linux_nobody_reads_of_windows():
    from ui import worker_error_catalogue as WE
    assert WE.CONNECTIONS.on_linux[0] and "Windows" not in " ".join(WE.CONNECTIONS.on_linux)
