"""tools/upgrade_check.py must notice what an update can break."""
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import upgrade_check as check  # noqa: E402

_NOTE = {
    "tables": {"speed_test": [[1, 100, 250.0], [2, 200, 251.0]]},
    "devices": [["00:11:32:00:00:20", "Family NAS", "Office", "", 1, 1, 1, 5]],
    "alerts": [[1, 100, "Host Down", "192.168.77.40", "went offline", None]],
    "settings": {"alert_rules/new_device/enabled": False},
}


def _after(**changes):
    note = copy.deepcopy(_NOTE)
    note.update(changes)
    return check.compare(_NOTE, note)


def test_a_clean_update_has_no_problems():
    assert _after() == []
    assert _after(tables={"speed_test": _NOTE["tables"]["speed_test"] + [[3, 300, 1.0]]}) == []


def test_each_kind_of_loss_is_named():
    assert "speed_test: 1 of 2 rows lost" in _after(tables={"speed_test": [[1, 100, 250.0]]})[0]
    assert "speed_test: 2 of 2 rows lost" in _after(tables={})[0]
    assert "device changed" in _after(devices=[])[0]
    assert "alert changed" in _after(alerts=[])[0]
    assert "setting changed" in _after(settings={"alert_rules/new_device/enabled": True})[0]


def test_a_new_alert_after_the_update_is_a_problem():
    more = _NOTE["alerts"] + [[2, 900, "Host Down", "(network)", "answering again", None]]
    assert "new alert after the update: Host Down on (network)" in _after(alerts=more)[0]
