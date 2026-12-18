"""Scan progress in plain words, with the technical text one hover away (first-run plan, C2)."""
from __future__ import annotations

import inspect
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

try:
    from ui.monitor_state import _MonitorStateMixin
    from ui.plugin_page_mixin import _PluginPageMixin, plain_scan_status
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)


@pytest.mark.parametrize("stage, raw, plain", [
    ("prescan", "Flushing DNS / ARP / IPv6 neighbour caches…", "Looking for devices…"),
    ("prescan", "Discovering devices — pinging subnet…", "Looking for devices…"),
    ("prescan", "Ping sweep: 50/254 hosts…", "Looking for devices: 50/254…"),
    ("prescan", "Pre-scan complete.  Starting module analysis…", "Identifying devices…"),
    ("devices", "Scanning ARP table and fingerprinting devices...", "Identifying devices…"),
    ("devices", "Timing: normal (gateway RTT 4 ms)", "Identifying devices…"),
    ("devices", "Identifying devices: 3/19…", "Identifying devices: 3/19…"),
    ("stp", "STP scan running (pid 9512)…", "Checking for wrongly connected switches…"),
    ("stp", "STP scan: 7s remaining...", "Checking for wrongly connected switches…"),
    ("storm", "Storm analysis running (pid 4)…", "Checking for traffic floods…"),
    ("wifi", "Scanning WiFi networks...", "Looking for nearby WiFi networks…"),
    ("ping", "Starting ping and DNS correlation (60 seconds)...", "Testing your connection…"),
    ("ping", "Ping/DNS correlation: 41s remaining...", "Testing your connection: 41 seconds left"),
    ("ping", "Ping/DNS correlation: 1s remaining...", "Testing your connection: 1 second left"),
])
def test_every_step_is_announced_in_plain_words(stage, raw, plain):
    assert plain_scan_status(stage, raw) == plain


def test_the_real_workers_still_send_texts_this_understands():
    """A reworded module text would silently lose the count or the seconds."""
    import modules.dns_correlator as dns
    import modules.name_resolver as names
    import modules.utils as utils
    assert "Ping sweep: {_count}/{len(hosts)} hosts…" in inspect.getsource(utils.ping_sweep_subnet)
    assert "Identifying devices: " in inspect.getsource(names)
    assert "{remaining}s remaining..." in inspect.getsource(dns)


def _window():
    win = SimpleNamespace(_status_bar=MagicMock(), _home_page=MagicMock(), _progress=MagicMock(),
                          _m1_result=None)
    win._set_status = lambda *a, **k: _MonitorStateMixin._set_status(win, *a, **k)
    return win


def test_the_status_bar_and_home_say_the_same_and_keep_the_detail():
    win = _window()
    _PluginPageMixin._set_scan_status(win, "prescan", "Ping sweep: 50/254 hosts…")
    win._status_bar.showMessage.assert_called_with("  Looking for devices: 50/254…")
    assert "Ping sweep: 50/254 hosts…" in win._status_bar.setToolTip.call_args[0][0]
    win._home_page.set_scan_progress.assert_called_with(
        "Looking for devices: 50/254…", "Ping sweep: 50/254 hosts…")
    win._progress.setRange.assert_called_with(0, 254)


def test_home_counts_down_once_the_devices_are_listed():
    """It stood at "Identifying devices: 21/21…" for the last 55 seconds of the scan."""
    win = _window()
    raw = "Ping/DNS correlation: 41s remaining..."
    _PluginPageMixin._set_scan_status(win, "ping", raw)
    win._home_page.set_scan_progress.assert_not_called()    # the devices come first
    win._m1_result = {"devices": []}
    _PluginPageMixin._set_scan_status(win, "ping", raw)
    win._home_page.set_scan_progress.assert_called_once_with(
        "Testing your connection: 41 seconds left", raw)


def test_the_next_ordinary_message_drops_the_old_detail():
    win = _window()
    _PluginPageMixin._set_scan_status(win, "stp", "STP scan running (pid 1)…")
    win._home_page.set_scan_progress.assert_not_called()    # Home follows the devices only
    win._set_status("Scan complete.")
    win._status_bar.setToolTip.assert_called_with("")


def test_no_scan_step_writes_its_raw_text_to_the_status_bar():
    from ui.dashboard import Dashboard
    for func in (_PluginPageMixin._launch_modules_impl, Dashboard._on_prescan_status):
        assert "_set_status(m)" not in inspect.getsource(func), func.__name__
    assert "Pre-scan in progress" not in inspect.getsource(Dashboard._start_full_scan)
