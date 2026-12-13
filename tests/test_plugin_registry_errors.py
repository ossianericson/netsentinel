"""The plugin registry download failure reaches the user translated (RULE-A2).

Both registry fetch workers (Settings → plugin manager, and the Recon scan-plugin
browser) emitted ``str(exc)``: the label lost ``explain()``, the tooltip lost the
exception type and the log lost the traceback. The Settings slot also printed the
raw text straight into its label, followed by a hint about the plugins folder,
which is not what fails when a download does.
"""
from __future__ import annotations

import urllib.error

import pytest

try:
    from PyQt6.QtWidgets import QApplication, QLabel
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)

_RAW = "raw-detail-7f3a"


def _failure() -> Exception:
    return urllib.error.URLError(ConnectionResetError(10054, _RAW))


def _dispose(*objs) -> None:
    for o in objs:
        try:
            o.deleteLater()
        except RuntimeError:
            pass  # already deleted by Qt
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()


def _emitted_by(worker, monkeypatch, exc) -> list:
    def _raise(url):
        raise exc

    monkeypatch.setattr("modules.plugin_registry.fetch_registry", _raise)
    got: list = []
    worker.error.connect(got.append)
    worker.run()   # synchronous: the signal is delivered directly on this thread
    return got


def test_settings_registry_worker_emits_the_exception(monkeypatch):
    from ui.pages.settings_cards import _FetchRegistryWorker

    exc = _failure()
    worker = _FetchRegistryWorker("https://registry.invalid/index.json")
    try:
        got = _emitted_by(worker, monkeypatch, exc)
        assert len(got) == 1 and got[0] is exc
    finally:
        _dispose(worker)


def test_recon_registry_worker_emits_the_exception(monkeypatch):
    from ui.tabs_recon import _ScanPluginRegistryFetchThread

    exc = _failure()
    worker = _ScanPluginRegistryFetchThread("https://registry.invalid/index.json")
    try:
        got = _emitted_by(worker, monkeypatch, exc)
        assert len(got) == 1 and got[0] is exc
    finally:
        _dispose(worker)


def test_settings_registry_failure_shows_the_catalogue_text_not_the_raw_error():
    from ui.pages.settings_cards import _SettingsCardsMixin
    from ui.worker_error_catalogue import PLUGIN_REGISTRY

    class _Card:
        pass

    card = _Card()
    card._pm_status = QLabel()
    try:
        _SettingsCardsMixin._pm_on_registry_error(card, _failure())
        text = card._pm_status.text()
        assert PLUGIN_REGISTRY.what in text
        assert _RAW not in text
        assert "plugins folder" not in text
        # the raw text stays reachable: tooltip and "Copy error details"
        from ui.error_display import _detail_for
        assert _RAW in _detail_for(card._pm_status)._raw
    finally:
        _dispose(card._pm_status)
