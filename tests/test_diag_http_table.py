"""Health Check's HTTP section — one table row per configured endpoint (PR #57).

PR #57 replaced three fixed, colour-coded "● name: status" labels with a table, so a
profile can list any number of endpoints, but its Status column came out as plain
text while the Ping and DNS tables beside it colour theirs (RULE 6).
"""
from __future__ import annotations

import pytest

try:
    from PyQt6.QtWidgets import QApplication

    from ui import styles as _s
    from ui.scan_enrichment import ScanEnrichmentMixin
    from ui.tabs_helpers import _table
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)

from modules.network_diagnostics import HttpResult


class _Stub(ScanEnrichmentMixin):
    pass


@pytest.fixture
def stub():
    s = _Stub()
    s._diag_http_table = _table(["Endpoint", "Status", "Latency (ms)"])
    yield s
    try:
        s._diag_http_table.deleteLater()  # RULE-WIN4
    except RuntimeError:
        pass  # already destroyed
    for _ in range(3):
        QApplication.instance().processEvents()


def test_every_endpoint_gets_a_row_with_a_coloured_status(stub):
    results = [
        HttpResult(url="http://one.example.org/a", status_code=204, latency_ms=12.4, status="OK"),
        HttpResult(url="https://two.example.org/b", status_code=302, latency_ms=40.0, status="PARTIAL"),
        HttpResult(url="https://three.example.org/c", status_code=0, latency_ms=-1.0, status="FAIL"),
        HttpResult(url="https://four.example.org/d", status_code=200, latency_ms=8.0, status="OK"),
    ]

    stub._fill_diag_http_table(results)

    table = stub._diag_http_table
    assert table.rowCount() == 4
    rows = [[table.item(r, c).text() for c in range(3)] for r in range(4)]
    assert rows[0] == ["http://one.example.org/a", "OK (204)", "12"]
    assert rows[2] == ["https://three.example.org/c", "FAIL (—)", "—"]
    colours = [table.item(r, 1).foreground().color().name().upper() for r in range(4)]
    assert colours == [_s.GREEN.upper(), _s.AMBER.upper(), _s.RED.upper(), _s.GREEN.upper()]


def test_a_new_run_replaces_the_previous_rows(stub):
    stub._fill_diag_http_table([HttpResult(url="http://a.example.org/", status="OK")] * 3)
    stub._fill_diag_http_table([HttpResult(url="http://b.example.org/", status="FAIL")])

    assert stub._diag_http_table.rowCount() == 1
