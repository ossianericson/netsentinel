"""A1 (RULE-T7): a Probe Targets save reaches the running monitors without a restart.

Probe Targets audit 2026-12-11, F1: after Save, the DNS-latency check asked about the new
hosts while the always-on availability worker kept probing the old ones until restart.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

QtWidgets = pytest.importorskip("PyQt6.QtWidgets")

import app  # noqa: E402
from modules import availability_monitor as am  # noqa: E402
from modules.probe_settings import DEFAULTS, settings_fields  # noqa: E402
from ui.dashboard import Dashboard  # noqa: E402
from ui.tabs_diag_extra import _DiagExtraTabsMixin  # noqa: E402
from ui.tabs_logger import _LoggerTabMixin  # noqa: E402
from workers.availability_worker import AvailabilityWorker  # noqa: E402

_NEW_HOSTS = ("192.0.2.21", "192.0.2.22")


def _flush():
    for _ in range(3):
        QtWidgets.QApplication.instance().processEvents()


@pytest.fixture
def appdata(monkeypatch, tmp_path):
    monkeypatch.setattr("modules.app_paths.get_app_data_dir", lambda: tmp_path)
    return tmp_path


@pytest.fixture
def settings_page(appdata):
    from ui.pages.settings_page import SettingsPage
    pages = []

    def build():
        pages.append(SettingsPage())
        return pages[-1]

    yield build
    for page in pages:
        page.deleteLater()
    _flush()


def _card(page):
    return next(card for card, title, _, _ in page._all_cards if title == "Probe Targets")


def _save(page, **values):
    card = _card(page)
    fields = dict(zip(settings_fields(DEFAULTS), card.findChildren(QtWidgets.QLineEdit),
                      strict=True))
    for key, value in values.items():
        fields[key].setText(value)
    buttons = {b.text(): b for b in card.findChildren(QtWidgets.QPushButton)}
    buttons["Save"].click()


def test_after_save_the_next_cycle_probes_the_new_hosts(settings_page, monkeypatch):
    page = settings_page()
    worker = AvailabilityWorker(
        store=MagicMock(), interval_s=60,
        targets=[am.TargetConfig(h) for h in DEFAULTS.availability_hosts],
        jitter_hosts=list(DEFAULTS.availability_hosts),
    )
    try:
        window = SimpleNamespace(_settings_page=page, _refresh_mtr_target=MagicMock(),
                                 _offer_logger_restart=MagicMock(), _net_info={})
        app._wire_probe_settings(window, worker)
        pinged = []
        monkeypatch.setattr(am, "_ping", lambda host: pinged.append(host) or 5.0)
        monkeypatch.setattr(am, "_ping_jitter", lambda host: (pinged.append(host) or 5.0, 0.4))

        _save(page, ping_hosts=", ".join(_NEW_HOSTS))
        worker._monitor.run_cycle()

        assert pinged == list(_NEW_HOSTS)
        assert worker._monitor.jitter_hosts == frozenset(_NEW_HOSTS)
        # The DNS-latency hold-back asks about exactly the hosts being probed.
        assert Dashboard._dns_outage_hosts(window) == _NEW_HOSTS
        window._refresh_mtr_target.assert_called_once()
        window._offer_logger_restart.assert_called_once()
    finally:
        worker.deleteLater()
        _flush()


def test_a_rejected_save_changes_no_monitor(settings_page):
    page = settings_page()
    seen = []
    page.probe_settings_changed.connect(seen.append)
    _save(page, ping_hosts="goo gle.com")
    assert seen == []


def test_damaged_file_shows_an_amber_note_until_saved(appdata, settings_page):
    (appdata / "probe-settings.json").write_text("{not json", encoding="utf-8")
    page = settings_page()
    note = next(lbl for lbl in _card(page).findChildren(QtWidgets.QLabel)
                if "could not be read" in lbl.text())
    assert not note.isHidden()
    from ui import styles as _s
    assert _s.AMBER.lower() in note.styleSheet().lower()
    _save(page, ping_hosts=", ".join(_NEW_HOSTS))
    assert note.isHidden()


def test_readable_file_shows_no_note(settings_page):
    page = settings_page()
    notes = [lbl for lbl in _card(page).findChildren(QtWidgets.QLabel)
             if "could not be read" in lbl.text()]
    assert all(lbl.isHidden() for lbl in notes)


def test_hop_by_hop_target_follows_the_profile_unless_typed():
    field = QtWidgets.QLineEdit(DEFAULTS.ping_hosts[0])
    host = SimpleNamespace(_mtr_target=field, _mtr_profile_target=DEFAULTS.ping_hosts[0])
    try:
        new = SimpleNamespace(ping_hosts=_NEW_HOSTS)
        _DiagExtraTabsMixin._refresh_mtr_target(host, new)
        assert field.text() == _NEW_HOSTS[0]

        field.setText("my.router.example.org")
        _DiagExtraTabsMixin._refresh_mtr_target(host, SimpleNamespace(ping_hosts=("192.0.2.9",)))
        assert field.text() == "my.router.example.org"
    finally:
        field.deleteLater()
        _flush()


def _logger_host(running: bool):
    worker = MagicMock()
    worker.isRunning.return_value = running
    host = SimpleNamespace(_logger_worker=worker)

    def toggle():
        worker.isRunning.return_value = not worker.isRunning.return_value
        host.toggles = getattr(host, "toggles", 0) + 1
    host._toggle_logger = toggle
    host._restart_logger = lambda: _LoggerTabMixin._restart_logger(host)
    return host


def test_running_logger_is_offered_a_restart(monkeypatch):
    shown = []
    monkeypatch.setattr("ui.widgets.toast.ToastManager.show",
                        lambda *a, **k: shown.append((a, k)))
    _LoggerTabMixin._offer_logger_restart(_logger_host(running=False), DEFAULTS)
    assert shown == []

    host = _logger_host(running=True)
    _LoggerTabMixin._offer_logger_restart(host, DEFAULTS)
    assert len(shown) == 1
    assert shown[0][1]["action_label"] == "Restart logger"
    shown[0][1]["action_callback"]()
    assert host.toggles == 2                       # stopped, then started again
    assert host._logger_worker.isRunning()
