"""modules/modem_context.py — modem readings next to each connection-watch drop.

The modem is polled every few minutes (modem_signal_log), so each drop gets the
nearest stored reading and how far from the drop it was taken. A reading that
has not changed for several polls while others did is flagged as stale.
"""
from __future__ import annotations

import pytest

from modules import layer_watch as lw
from modules import modem_context as mc
from modules.metric_store_schema import ModemSignalPoint
from modules.zte_client import ZteMC889Client, carriers_to_json

from tests.test_zte_carriers import LIVE_RAW


def _pt(ts, lte_rsrp=-85.0, lte_snr=3.8, nr_rsrp=-74.0, nr_sinr=4.5, carriers=True, **kw):
    fields = dict(
        ts=ts, network_type="ENDC", signal_bars=5, cell_id="50e9a66", enb_id=None, mcc="240",
        mnc="08", wan_ip=None, nr5g_band="n78", nr5g_rsrp=nr_rsrp, nr5g_sinr=nr_sinr,
        nr5g_rsrq=-12.0, nr5g_pci=277, nr5g_arfcn=642048, lte_band="LTE BAND 7",
        lte_rsrp=lte_rsrp, lte_snr=lte_snr, lte_rsrq=-14.0, lte_pci=439, lte_earfcn=2850,
        lte_rssi=-51.0, nr5g_rssi=-61.3,
        carriers=carriers_to_json(ZteMC889Client._parse(LIVE_RAW).carriers) if carriers else None,
    )
    fields.update(kw)
    return ModemSignalPoint(**fields)


def _episode(ts, layer=lw.LAYER_TCP):
    return lw.Episode(layer=layer, start_ts=ts, end_ts=ts + 4, rounds=3)


def test_import():
    assert callable(mc.drop_readings)


def test_nearest_reading_and_its_offset():
    pts = [_pt(1000), _pt(1180), _pt(1360)]
    got = mc.nearest(pts, 1200.0)
    assert got is not None
    p, offset = got
    assert p.ts == 1180 and offset == pytest.approx(-20.0)     # taken 20 s before the drop


def test_no_reading_within_the_window():
    assert mc.nearest([_pt(1000)], 1000.0 + mc.MAX_GAP_S + 1) is None
    assert mc.nearest([], 1000.0) is None


# Calibrated on the reference modem's 1,083 stored polls (Oct–Nov 2026): integer
# RSRP/RSRQ legitimately sit still for an hour or more at a fixed location
# (LTE RSRP 83 polls, NR RSRQ 122), while SNR never repeated more than 5 times.

def test_field_unchanged_for_many_polls_is_flagged():
    n = mc.STALE_FIELD_POLLS
    pts = [_pt(1000 + 180 * i, lte_rsrp=-85.0 - (i % 3), lte_snr=3.8 + i, nr_sinr=4.0 + i / 2)
           for i in range(n)]
    stale = mc.stale_fields(pts, pts[-1])
    assert stale.get("nr5g_rsrp") == n
    assert "lte_snr" not in stale and "nr5g_sinr" not in stale and "lte_rsrp" not in stale


def test_field_unchanged_for_a_few_polls_is_normal():
    pts = [_pt(1000 + 180 * i, lte_snr=3.8 + i) for i in range(mc.STALE_FIELD_POLLS - 1)]
    assert "nr5g_rsrp" not in mc.stale_fields(pts, pts[-1])


def test_whole_reading_identical_for_several_polls_is_frozen():
    """SINR/SNR jitter every poll on a live radio; when they too repeat, the
    modem is not updating — the reading as a whole is flagged, not each field."""
    pts = [_pt(1000 + 180 * i) for i in range(mc.FROZEN_POLLS)]
    assert mc.frozen_polls(pts, pts[-1]) == mc.FROZEN_POLLS
    assert mc.stale_fields(pts, pts[-1]) == {}
    moving = [_pt(1000 + 180 * i, lte_snr=3.8 + i) for i in range(mc.FROZEN_POLLS)]
    assert mc.frozen_polls(moving, moving[-1]) == 0


def test_reading_summary_lists_every_carrier():
    text = mc.summarize(_pt(1000))
    assert text == ("4G B7 RSRP -85 SINR 3.8 RSSI -51 · +B3 RSRP -79 SINR 10.0 · "
                    "+B3 RSRP -83 SINR 9.1 · +B7 RSRP -82 SINR 13.2 · "
                    "5G n78 RSRP -74 SINR 4.5")


def test_reading_summary_without_carrier_json_uses_columns():
    text = mc.summarize(_pt(1000, carriers=False))
    assert text == "4G B7 RSRP -85 SINR 3.8 RSSI -51 · 5G n78 RSRP -74 SINR 4.5"


def test_summary_marks_stale_values():
    text = mc.summarize(_pt(1000), stale={"nr5g_rsrp": 12})
    assert "5G n78 RSRP -74 (unchanged ×12) SINR 4.5" in text


def test_summary_marks_a_frozen_reading():
    text = mc.summarize(_pt(1000), frozen=5)
    assert text.endswith("— identical for 5 polls, the modem may not be updating")


def test_drop_readings_pair_each_drop_with_its_reading():
    pts = [_pt(1000), _pt(1180, lte_snr=-2.0), _pt(1360)]
    res = lw.build_result([], duration_s=120)
    res.episodes = [_episode(1190.0), _episode(1355.0)]
    res.modem_samples = pts
    lines = mc.drop_readings(res)
    assert len(lines) == 2
    assert lines[0].episode_ts == 1190.0 and lines[0].point.ts == 1180
    assert lines[0].offset_s == pytest.approx(-10.0)
    assert "SINR -2.0" in lines[0].text


def test_drop_readings_empty_without_samples():
    res = lw.build_result([], duration_s=120)
    res.episodes = [_episode(1190.0)]
    assert mc.drop_readings(res) == []


def test_drop_reading_line_says_when_it_was_taken():
    pts = [_pt(1180)]
    res = lw.build_result([], duration_s=120)
    res.episodes = [_episode(1190.0)]
    res.modem_samples = pts
    line = mc.drop_readings(res)[0]
    assert mc.format_drop_reading(line).endswith("(reading 10 s before)")
