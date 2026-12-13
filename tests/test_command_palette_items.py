"""Regression: the command palette's item list must build from the real mixin.

Root cause (v2.7.2): the legacy-nav deletion in the release commit removed
`_NavBuilderMixin._MONITOR_PAGES` together with the flat sidebar it sat beside,
but `_build_palette_items()` still reads it. Every Ctrl+K / rail-search click
raised AttributeError and opened the "Unhandled Error" dialog instead of the
palette; under the chaos harness the stacked modals ended the process with
0xC0000409. `test_command_palette_leak.py` stubs `_build_palette_items()`, so
nothing exercised the real method — this file runs it unstubbed.
"""
import pytest

pytest.importorskip("PyQt6")

from ui.nav.builder import _NavBuilderMixin  # noqa: E402
from ui.nav.labels import NavLabel as L  # noqa: E402
from ui.nav.rail import _NavEntry  # noqa: E402


class _StoppedWorker:
    def isRunning(self) -> bool:
        return False


class _Host(_NavBuilderMixin):
    """The real mixin with only the state `_build_palette_items()` reads."""

    def __init__(self) -> None:
        self._bw_worker = _StoppedWorker()
        self._nav_sections = [{
            "name": "Monitor",
            "icon": "monitor",
            "entries": [
                _NavEntry(label=L.LIVE_BANDWIDTH, page=None),
                _NavEntry(label=L.DEVICES, page=None),
            ],
        }]


def test_palette_items_build_from_the_real_mixin():
    items = _Host()._build_palette_items()

    labels = [i["label"] for i in items]
    assert f"{L.LIVE_BANDWIDTH}  ○ Not running" in labels
    assert f"Start {L.LIVE_BANDWIDTH}" in labels
    assert str(L.DEVICES) in labels


def test_every_monitor_page_worker_is_a_dashboard_attribute_name():
    # The palette reads these with getattr(); a typo'd name reads as
    # "Not running" forever instead of failing.
    for label, attr in _NavBuilderMixin._MONITOR_PAGES.items():
        assert attr.startswith("_") and attr.endswith("_worker"), (label, attr)
