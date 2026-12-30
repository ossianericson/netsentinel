"""Tests for tools/build_oui_table.py: IEEE's list is a feed, so it is read before it replaces the old table (RULE-FEED1)."""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import build_oui_table as build  # noqa: E402

HEAD = "Registry,Assignment,Organization Name,Organization Address\r\n"


def test_reads_ieees_own_files():
    text = (HEAD + 'MA-L,0050C2,"IEEE Registration Authority",445 Hoes Lane\r\n'
            'MA-L,000000,XEROX CORPORATION,M/S 105-50C\r\n'
            'MA-S,0050C2001,"JMBS  Developpements ",Somewhere\r\n'
            'MA-L,ACDE48,Private,\r\n'
            'MA-L,00000C,"Cisco Systems, Inc",170 WEST TASMAN DRIVE\r\n')
    assert build.from_csv(text) == {
        "000000": "Xerox Corporation", "0050C2001": "JMBS Developpements", "00000C": "Cisco Systems, Inc"}


def test_reads_the_same_list_as_json():
    data = {"000000": "XEROX CORPORATION\nM/S 105-50C\nUnited States", "ACDE48": "Private"}
    assert build.from_json(json.dumps(data)) == {"000000": "Xerox Corporation"}


@pytest.mark.parametrize("text", ["", "<html>503 Service Unavailable</html>", HEAD, "a,b,c\r\n1,2,3\r\n"])
def test_an_error_page_is_no_list(text):
    with pytest.raises(build.NotTheList):
        build.from_csv(text)


def _full(n=40_000):
    table = {f"{i * 7 + 0x100000:06X}": f"Maker {i}" for i in range(n)}
    return {**table, **{prefix: f"{name}, Inc." for prefix, name in build.LANDMARKS.items()}}


def test_a_list_that_lost_entries_does_not_replace_the_old_one(tmp_path):
    path = tmp_path / "table.tsv.gz"
    build.write(_full(), path)
    before = path.read_bytes()
    short = dict(list(_full().items())[2_500:])      # six percent gone, more than a year of changes
    with pytest.raises(build.NotTheList):
        build.write(short, path)
    assert path.read_bytes() == before


def test_a_list_without_the_well_known_makers_is_refused(tmp_path):
    table = _full()
    table[next(iter(build.LANDMARKS))] = "Somebody Else"
    with pytest.raises(build.NotTheList):
        build.write(table, tmp_path / "table.tsv.gz")
    assert not list(tmp_path.iterdir())


def test_the_same_list_makes_the_same_file(tmp_path):
    """Otherwise every run would be a change in git."""
    a, b = tmp_path / "a.gz", tmp_path / "b.gz"
    build.write(_full(), a)
    build.write(dict(reversed(list(_full().items()))), b)
    assert a.read_bytes() == b.read_bytes()
    first = gzip.decompress(a.read_bytes()).decode().split("\n")[0]
    assert first.split("\t")[0] == min(_full())
