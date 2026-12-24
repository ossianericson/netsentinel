"""Pages on a small laptop: nothing lies over its neighbour, no value is cut in half.

1080p at 150 % leaves 1280 x 672 for the window, half a 1080p screen 960 x 1000. The five page
types below failed there. All pages together: tools/first_run_walk.py.
"""
import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QApplication

from tests._small_window import SIZES, load_a_font, small_window


def _monitor_status(_tmp_path):
    from ui.pages.monitor_overview_page import MonitorOverviewPage
    return MonitorOverviewPage()


def _custom_triggers(_tmp_path):
    from ui.pages.trigger_builder_page import TriggerBuilderPage
    return TriggerBuilderPage(store=None)


def _geolocation_map(_tmp_path):
    from ui.pages.geo_map_page import GeoMapPage
    return GeoMapPage()


def _inventory_changes(tmp_path):
    from modules.metric_store import MetricStore
    from ui.pages.inventory_page import InventoryPage
    return InventoryPage(store=MetricStore(db_path=tmp_path / "x.db"))


def _network_doc(_tmp_path):
    from ui.pages.network_doc_page import NetworkDocPage
    return NetworkDocPage()


@pytest.fixture(autouse=True)
def _app_style(qt_app):
    from ui import styles as _s
    load_a_font()
    was = qt_app.styleSheet()
    qt_app.setStyleSheet(_s.MAIN_STYLE + _s.get_app_qss())
    yield
    qt_app.setStyleSheet(was)


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("build", [_monitor_status, _custom_triggers, _geolocation_map,
                                   _inventory_changes, _network_doc])
def test_nothing_overlaps_and_no_value_is_cut(build, size, tmp_path, monkeypatch):
    if build is _geolocation_map and size[0] < 700:
        pytest.skip("two cards side by side with a world map: needs more than half a screen")
    monkeypatch.setattr("modules.trigger_expression.get_app_data_dir", lambda: tmp_path)
    page = build(tmp_path)
    with small_window(page, size) as faults:
        assert faults() == []
    page.deleteLater()
    for _ in range(3):
        QApplication.processEvents()
