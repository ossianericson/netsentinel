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


@pytest.mark.parametrize("size", SIZES)
def test_the_speed_test_starts_and_answers_without_scrolling(size, monkeypatch):
    """The page's one button stood 887 px down: off the screen of a 1366 x 768 laptop, and of a
    Full HD one at 125 %. All pages: tests/test_button_states_golden.py."""
    from ui.pages.speed_test_page import SpeedTestPage
    monkeypatch.setattr(SpeedTestPage, "_fetch_servers", lambda self: None)     # no network, no thread
    page = SpeedTestPage()
    with small_window(page, size) as faults:
        assert faults() == []
        button, status = page._btn_run, page._status_lbl
        assert button.visibleRegion().boundingRect().height() == button.height()
        assert button.mapTo(page, button.rect().bottomLeft()).y() < 160, "at the top, under the title"
        page._set_status("The test server did not answer.")
        assert faults() == [] and not status.visibleRegion().isEmpty(), "and so is what it says"
        if size[1] >= 520:
            gauge = page._gauge
            middle = gauge.mapTo(page, gauge.rect().center()).y()
            assert middle < page.height(), "the figure in the middle of the gauge is in view"
    page.deleteLater()
    for _ in range(3):
        QApplication.processEvents()
