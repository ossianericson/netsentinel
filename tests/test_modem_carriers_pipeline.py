"""Every carrier must survive the whole path into modem_signal_log (RULE-DBG5).

zte_client._parse -> plugins/zte_plugin.get_status -> ScanEnrichmentMixin
(modem routing) -> Dashboard._on_modem_signal -> MetricStore.record_modem_signal
-> query_modem_signal_log. Each hop is the real code; nothing below hands a
populated carrier list to a consumer by hand.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
from unittest.mock import MagicMock

import pytest

try:
    from PyQt6.QtCore import QSettings
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)

from modules.metric_store import MetricStore
from modules.metric_store_schema import _SCHEMA_VERSION
from modules.zte_client import ZteMC889Client

from tests.test_zte_carriers import LIVE_RAW

_PLUGIN = Path(__file__).resolve().parents[1] / "plugins" / "zte_plugin.py"


def _plugin_status(monkeypatch):
    spec = importlib.util.spec_from_file_location("_zte_pipeline_test", str(_PLUGIN))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class _Client:
        host = "192.168.254.1"

        def get_signal_data(self):
            return ZteMC889Client._parse(LIVE_RAW)

    monkeypatch.setattr(mod, "_load_credentials", lambda: ("192.168.254.1", "pw"))
    mod._CACHE["client"] = _Client()
    return mod.get_status()


def _enriched(status):
    from ui.scan_enrichment import ScanEnrichmentMixin
    seen = []

    class _S(ScanEnrichmentMixin):
        def _refresh_hardware_badge(self):
            pass  # badge lives on another mixin — not under test

        def _on_modem_signal(self, data):
            seen.append(data)

    s = _S()
    s._plugin_pages = {}
    s._on_hardware_plugin_result({
        "info": {"name": "ZTE MC889", "type": "modem", "ip": "192.168.254.1"},
        "status": status, "clients": [], "_instance_id": "x", "_path": "zte_plugin.py",
    })
    assert len(seen) == 1
    return seen[0]


def test_schema_has_carrier_columns(tmp_path):
    assert _SCHEMA_VERSION >= 24
    store = MetricStore(db_path=tmp_path / "t.db")
    store.record_modem_signal(ts=100, lte_rsrp=-85.0, lte_rssi=-51.0, nr5g_rssi=-61.3,
                              carriers='[{"role":"PCC"}]')
    p = store.query_modem_signal_log(hours=1e6)[0]
    assert (p.lte_rssi, p.nr5g_rssi, p.carriers) == (-51.0, -61.3, '[{"role":"PCC"}]')


def test_plugin_reports_every_carrier(monkeypatch):
    status = _plugin_status(monkeypatch)
    extra = status["extra"]
    assert extra["lte_rssi_dbm"] == -51.0
    assert [c["band"] for c in extra["carriers"]] == ["B7", "B3", "B3", "B7", "n78"]


def test_every_carrier_reaches_modem_signal_log(monkeypatch, tmp_path):
    from modules.alert_baseline import RollingSeries
    from ui.dashboard import Dashboard

    data = _enriched(_plugin_status(monkeypatch))
    assert [c["role"] for c in data["carriers"]] == ["PCC", "SCC1", "SCC2", "SCC3", "NR"]

    store = MetricStore(db_path=tmp_path / "t.db")
    QSettings().setValue("logging/modem_enabled", True)
    fake = MagicMock()
    fake._m1_result = None
    fake._alert_engine = None
    fake._store = store
    fake._last_modem_log_ts = 0.0
    fake._modem_sinr_series = RollingSeries(maxlen=240)
    fake._modem_prev_network_type = None
    fake._modem_hist_cache = None
    fake._modem_signal_history = lambda: Dashboard._modem_signal_history(fake)
    Dashboard._on_modem_signal(fake, data)

    rows = store.query_modem_signal_log(hours=1e6)
    assert len(rows) == 1
    p = rows[0]
    assert (p.lte_rssi, p.nr5g_rssi) == (-51.0, pytest.approx(-61.3))
    from modules.zte_client import carriers_from_json
    got = [(c.role, c.band, c.earfcn, c.rsrp) for c in carriers_from_json(p.carriers)]
    assert got == [("PCC", "B7", 2850, -85.0), ("SCC1", "B3", 1650, -78.9),
                   ("SCC2", "B3", 1821, -83.4), ("SCC3", "B7", 2994, -81.5),
                   ("NR", "n78", 642048, -74.0)]
