"""Tests for ui/pages/geo_map_page.py"""
from __future__ import annotations

import pytest

try:
    from PyQt6.QtWidgets import QApplication
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)


def _make_store(tmp_path):
    from modules.metric_store import MetricStore
    return MetricStore(db_path=tmp_path / "test.db")


@pytest.fixture
def page(tmp_path):
    from ui.pages.geo_map_page import GeoMapPage
    store = _make_store(tmp_path)
    p = GeoMapPage(store=store)
    yield p
    try:
        p.deleteLater()
    except RuntimeError:
        pass  # already deleted
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()
    store.close()


def test_import():
    from ui.pages.geo_map_page import GeoMapPage  # noqa: F401


def test_instantiation(page):
    assert page is not None


def test_has_navigate_requested_signal(page):
    """Geo Map's empty state routes to Threat Intel (its data source), not a
    device scan — see commit 8a2e797. navigate_requested carries the CTA."""
    assert hasattr(page, "navigate_requested")


def test_on_geo_result_does_not_crash(page):
    """Injecting geo results should not crash the page."""
    results = [{"ip": "93.184.216.34", "country": "US", "city": "Norwell",
                "lat": 42.1596, "lon": -70.8217}]
    slot = getattr(page, "on_geo_result", None) or getattr(page, "on_result", None)
    if slot:
        slot(results)
    assert page is not None


# ── R3 / Q5: a blocked GeoLite download has a way forward ─────────────────────

def _run_import(page, src):
    """Drive the real import worker to completion (it runs on its own thread)."""
    import time
    page._start_import(str(src))
    app = QApplication.instance()
    deadline = time.monotonic() + 10
    while page._import_worker.isRunning() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    page._import_worker.wait(2000)
    for _ in range(5):
        app.processEvents()


@pytest.fixture
def isolated_db(tmp_path, monkeypatch, page):
    """Point the import and the page's locator at a database path inside tmp_path."""
    from modules import geo_locator
    dest = tmp_path / "appdata" / "GeoLite2-City.mmdb"
    monkeypatch.setattr(geo_locator, "db_path", lambda: dest)
    page._locator = geo_locator.GeoLocator(mmdb_path=dest)
    yield dest
    page._locator.close()


def test_import_button_is_there_with_or_without_a_database(page):
    assert page._btn_import.text() == "Import a .mmdb file…"
    assert page._btn_import.isEnabled()


def test_importing_a_city_database_loads_it(page, isolated_db, tmp_path):
    pytest.importorskip("maxminddb")
    from tests._mmdb_fixture import mmdb_bytes
    from ui import styles as _s
    src = tmp_path / "GeoLite2-City (from a friend).mmdb"
    src.write_bytes(mmdb_bytes("GeoLite2-City"))

    _run_import(page, src)

    assert isolated_db.read_bytes() == src.read_bytes()
    assert page._locator.is_available
    assert page._db_status_lbl.text() == "GeoLite2-City.mmdb loaded"
    assert page._dl_status.text().startswith("Imported.")
    assert _s.GREEN.lower() in page._dl_status.styleSheet().lower()
    assert page._btn_import.isEnabled()


def test_importing_a_country_database_is_refused_in_plain_words(page, isolated_db, tmp_path):
    pytest.importorskip("maxminddb")
    from tests._mmdb_fixture import mmdb_bytes
    from ui import styles as _s
    src = tmp_path / "country.mmdb"
    src.write_bytes(mmdb_bytes("GeoLite2-Country"))

    _run_import(page, src)

    text = page._dl_status.text()
    assert "GeoLite2-Country" in text and "City database" in text and "kept" in text
    assert not isolated_db.exists()
    assert _s.RED.lower() in page._dl_status.styleSheet().lower()
    assert page._btn_import.isEnabled()


def test_a_file_that_cannot_be_read_shows_the_catalogue_message_not_the_raw_error(page, isolated_db, tmp_path):
    from ui import worker_error_catalogue as WE

    _run_import(page, tmp_path / "missing.mmdb")

    text = page._dl_status.text()
    assert WE.GEOLITE_IMPORT.what in text
    assert "missing.mmdb" not in text and "Errno" not in text


def test_a_blocked_download_points_to_the_import(page):
    """The worker hands over the exception; the message names the network and the way forward."""
    import socket
    from ui import worker_error_catalogue as WE

    page._on_quick_dl_error(socket.gaierror(11001, "RAW-getaddrinfo-text"))

    text = page._dl_status.text()
    assert WE.GEOLITE_DOWNLOAD.what in text
    assert "network may block" in text and "import" in text
    assert "RAW-getaddrinfo-text" not in text
    assert page._btn_quick_dl.isEnabled()
