"""Tests for modules/oui_table.py: the maker behind an address, from IEEE's list (data/ieee_oui.tsv.gz)."""
from __future__ import annotations

import gzip
import re

import pytest

from modules import oui_table


@pytest.fixture
def small_table(tmp_path, monkeypatch):
    """A list of our own, so that a renewed data file cannot change these answers."""
    rows = {"005056": "VMware, Inc.", "8C1F64": None, "8C1F64123": "Small Maker Ltd", "8C1F64ABC": "Other Maker GmbH",
            "8CC8F4": None, "8CC8F41": "Seven Digits AB"}
    path = tmp_path / "table.tsv.gz"
    path.write_bytes(gzip.compress("\n".join(f"{k}\t{v}" for k, v in rows.items() if v).encode()))
    monkeypatch.setattr(oui_table, "_path", lambda: path)
    oui_table._table.cache_clear()
    oui_table._split_ranges.cache_clear()
    yield path
    oui_table._table.cache_clear()
    oui_table._split_ranges.cache_clear()


@pytest.mark.parametrize("mac", ["00:50:56:ab:cd:ef", "00-50-56-AB-CD-EF", "005056abcdef", "00:50:56"])
def test_every_way_to_write_an_address(small_table, mac):
    assert oui_table.vendor(mac) == "VMware, Inc."


@pytest.mark.parametrize("mac, maker", [
    ("8c:1f:64:12:34:56", "Small Maker Ltd"),       # nine digits: 8C1F64 123
    ("8c:1f:64:ab:c4:56", "Other Maker GmbH"),
    ("8c:c8:f4:1f:00:01", "Seven Digits AB"),       # seven digits: 8CC8F4 1
    ("8c:1f:64:99:99:99", ""),                      # a part of the range that nobody has: no name, not the wrong one
    ("8c:1f:64", ""),
])
def test_the_smallest_range_decides(small_table, mac, maker):
    """scapy's list was asked by three bytes only, so the makers of small ranges were never found."""
    assert oui_table.vendor(mac) == maker


def test_a_range_shared_by_small_makers_is_known_as_such(small_table):
    assert oui_table.is_split("8c:c8:f4") and oui_table.is_split("8C1F64")
    assert not oui_table.is_split("00:50:56") and not oui_table.is_split("aa:bb:cc")


@pytest.mark.parametrize("mac", ["02:50:56:ab:cd:ef", "ff:ff:ff:ff:ff:ff", "", "no address", "aa:bb"])
def test_an_address_that_names_no_maker(small_table, mac):
    """The second digit 2, 6, A or E says that the device made its address up itself."""
    assert oui_table.vendor(mac) == ""


def test_a_missing_or_broken_file_is_no_vendor_and_no_crash(small_table, caplog):
    small_table.write_bytes(b"not a gzip file")
    oui_table._table.cache_clear()
    assert oui_table.vendor("00:50:56:ab:cd:ef") == ""
    assert "vendor list" in caplog.text


# ── The file that is shipped ──────────────────────────────────────────────────

def test_the_shipped_list_knows_the_makers_that_people_have_at_home():
    for mac, name in (("00:50:56:00:00:01", "VMware"), ("48:a6:b8:00:00:01", "Sonos"),
                      ("d8:3a:dd:00:00:01", "Raspberry Pi"), ("3c:22:fb:00:00:01", "Apple"),
                      ("b8:9a:2a:00:00:01", "Intel"), ("64:16:66:00:00:01", "Nest")):
        assert name in oui_table.vendor(mac), mac


def test_the_shipped_list_is_whole_and_tidy():
    table = oui_table._table()
    lengths = {n: sum(1 for key in table if len(key) == n) for n in (6, 7, 9)}
    assert lengths[6] > 35_000 and lengths[7] > 5_000 and lengths[9] > 5_000
    assert sum(lengths.values()) == len(table)
    assert all(re.fullmatch(r"[0-9A-F]+", key) for key in table)
    assert not [k for k, v in table.items() if not v or v != " ".join(v.split()) or len(v) > 150]
    shouted = [v for v in table.values() if v.isupper() and v != v.title()]
    assert not shouted, shouted[:5]
    assert not {"private", "ieee registration authority"} & {v.lower() for v in table.values()}
