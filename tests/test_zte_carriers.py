"""modules/zte_client.py — every carrier, not only the primary one.

The raw values below were captured live from the reference ZTE MC889
(192.168.254.1, Telenor Sweden, 2026-12-02): LTE B7 primary carrier plus
B3, B3 and B7 secondary carriers, with 5G n78 in EN-DC. The secondary-carrier
layout (index, PCI, active, band, EARFCN, bandwidth) was confirmed against
the modem's own neighbour-cell list (EARFCN/PCI pairs 1650/214, 1821/28,
2994/49).
"""
from __future__ import annotations

import pytest

from modules.zte_client import ZteMC889Client, _CMD_PARAMS

LIVE_RAW = {
    "network_type": "ENDC", "signalbar": "5", "cell_id": "50e9a66",
    "wan_active_band": "LTE BAND 7", "wan_active_channel": "2850", "lte_pci": "1b7",
    "lte_rsrp": "-85", "lte_rsrq": "-14", "lte_snr": "3.8", "lte_rssi": "-51",
    "lte_ca_pcell_band": "7", "lte_ca_pcell_bandwidth": "20.0", "lte_ca_pcell_freq": "2850",
    "lte_ca_pcell_pci": "439",
    "lte_multi_ca_scell_info": "1,214,1,3,1650,20;2,28,1,3,1821,15;3,49,1,7,2994,10;",
    "lte_multi_ca_scell_sig_info": ("-78.9,-11.7,10.0,-59.4,0,1;-83.4,-11.1,9.1,-64.6,0,1;"
                                    "-81.5,-8.7,13.2,-65.0,0,1;"),
    "wan_lte_ca": "ca_deactivated",
    "Z5g_rsrp": "-74", "Z5g_SINR": "4.5", "Z5g_rsrq": "-12", "Z5g_rssi": "-61.3",
    "nr5g_action_band": "n78", "nr5g_action_channel": "642048", "nr5g_pci": "277",
    "endc_info": "",
}


def test_every_carrier_parameter_is_requested():
    for key in ("lte_rssi", "Z5g_rssi", "lte_ca_pcell_band", "lte_ca_pcell_bandwidth",
                "lte_ca_pcell_freq", "lte_ca_pcell_pci", "lte_multi_ca_scell_info",
                "lte_multi_ca_scell_sig_info", "wan_lte_ca"):
        assert key in _CMD_PARAMS.split(","), key


def test_rssi_is_parsed():
    d = ZteMC889Client._parse(LIVE_RAW)
    assert d.lte_rssi_dbm == -51.0
    assert d.nr5g_rssi_dbm == pytest.approx(-61.3)


def test_all_carriers_in_order():
    d = ZteMC889Client._parse(LIVE_RAW)
    got = [(c.role, c.rat, c.band, c.earfcn, c.pci, c.bandwidth_mhz) for c in d.carriers]
    assert got == [
        ("PCC",  "LTE", "B7",  2850,   439, 20.0),
        ("SCC1", "LTE", "B3",  1650,   214, 20.0),
        ("SCC2", "LTE", "B3",  1821,   28,  15.0),
        ("SCC3", "LTE", "B7",  2994,   49,  10.0),
        ("NR",   "NR5G", "n78", 642048, 277, None),
    ]


def test_carrier_signal_values():
    d = ZteMC889Client._parse(LIVE_RAW)
    pcc, scc1, scc2, scc3, nr = d.carriers
    assert (pcc.rsrp, pcc.rsrq, pcc.sinr, pcc.rssi) == (-85.0, -14.0, 3.8, -51.0)
    assert (scc1.rsrp, scc1.rsrq, scc1.sinr, scc1.rssi) == (-78.9, -11.7, 10.0, -59.4)
    assert (scc2.rsrp, scc2.sinr) == (-83.4, 9.1)
    assert (scc3.rsrp, scc3.sinr) == (-81.5, 13.2)
    assert (nr.rsrp, nr.rsrq, nr.sinr, nr.rssi) == (-74.0, -12.0, 4.5, pytest.approx(-61.3))


def test_lte_only_modem_has_no_nr_carrier_and_no_scells():
    raw = {k: v for k, v in LIVE_RAW.items()
           if not k.startswith(("Z5g", "nr5g")) and "scell" not in k}
    raw["network_type"] = "LTE"
    d = ZteMC889Client._parse(raw)
    assert [c.role for c in d.carriers] == ["PCC"]


def test_pcc_falls_back_to_legacy_keys_and_hex_pci():
    raw = {k: v for k, v in LIVE_RAW.items() if not k.startswith("lte_ca_pcell")}
    pcc = ZteMC889Client._parse(raw).carriers[0]
    assert (pcc.band, pcc.earfcn, pcc.pci, pcc.bandwidth_mhz) == ("B7", 2850, 439, None)


def test_malformed_scell_strings_are_skipped_not_fatal():
    raw = dict(LIVE_RAW, lte_multi_ca_scell_info="1,214,1;garbage;2,28,1,3,1821,15;",
               lte_multi_ca_scell_sig_info="x;")
    d = ZteMC889Client._parse(raw)
    sccs = [c for c in d.carriers if c.role.startswith("SCC")]
    assert [(c.band, c.earfcn) for c in sccs] == [("B3", 1821)]
    assert sccs[0].rsrp is None


def test_carrier_dicts_round_trip_through_json():
    import json
    from modules.zte_client import carriers_from_json, carriers_to_json
    d = ZteMC889Client._parse(LIVE_RAW)
    text = carriers_to_json(d.carriers)
    assert json.loads(text)[0]["band"] == "B7"
    assert carriers_from_json(text) == d.carriers
    assert carriers_from_json(None) == [] and carriers_from_json("not json") == []
