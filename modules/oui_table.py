"""
Who made it: the maker behind a hardware address, from IEEE's public list.

IEEE sells makers a range of addresses: 24 bits long for the large ones, 28 or 36 bits for the small
ones, which share a range of 24. The smallest range that fits decides. A shared range of which nobody
holds this part names no maker, and never its neighbour.

``data/ieee_oui.tsv.gz`` is made by ``tools/build_oui_table.py``. It is read once, at the first look-up.
"""
from __future__ import annotations

import gzip
import logging
import re
import sys
from functools import lru_cache
from pathlib import Path
from typing import Dict, FrozenSet

_log = logging.getLogger(__name__)

_LENGTHS = (9, 7, 6)     # hex digits of a range, the smallest range first


def _path() -> Path:
    base = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent  # type: ignore[attr-defined]
    return base / "data" / "ieee_oui.tsv.gz"


@lru_cache(maxsize=1)
def _table() -> Dict[str, str]:
    """{range in capital hex digits: maker}. Empty when the file cannot be read."""
    try:
        text = gzip.decompress(_path().read_bytes()).decode("utf-8")
        return dict(line.split("\t", 1) for line in text.split("\n") if line)  # type: ignore[misc]
    except (OSError, EOFError, ValueError):
        _log.warning("the vendor list could not be read, so makers stay unknown", exc_info=True)
        return {}


@lru_cache(maxsize=1)
def _split_ranges() -> FrozenSet[str]:
    table = _table()
    return frozenset(key[:6] for key in table if len(key) > 6 and key[:6] not in table)


def _digits(mac: str) -> str:
    return re.sub(r"[^0-9A-F]", "", mac.upper())


def vendor(mac: str) -> str:
    """The maker's name, "" when nobody holds the address or the device made it up itself."""
    digits = _digits(mac)
    if len(digits) < 6 or int(digits[1], 16) & 2:
        return ""
    table = _table()
    return next((table[digits[:n]] for n in _LENGTHS if digits[:n] in table), "")


def is_split(oui: str) -> bool:
    """True when small makers share this range, so that its first three bytes name nobody."""
    return _digits(oui)[:6] in _split_ranges()
