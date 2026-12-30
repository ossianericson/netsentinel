#!/usr/bin/env python3
"""
Renew data/ieee_oui.tsv.gz, the list that names the maker behind a hardware address.

    python tools/build_oui_table.py                      from IEEE (standards-oui.ieee.org)
    python tools/build_oui_table.py --csv oui.csv ...    from files downloaded before
    python tools/build_oui_table.py --json index.json    from the npm package "oui-data", which is the
                                                         same list as JSON

By hand, before a release. Neither the app nor its build downloads anything. The new list is read and
checked before it replaces the old one (RULE-FEED1).
"""
from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import re
import sys
import urllib.request
from pathlib import Path
from typing import Dict, Iterable, Tuple

TABLE = Path(__file__).resolve().parent.parent / "data" / "ieee_oui.tsv.gz"
_BASE = "https://standards-oui.ieee.org/"
SOURCES = [_BASE + part for part in ("oui/oui.csv", "oui28/mam.csv", "oui36/oui36.csv", "iab/iab.csv")]

#: Not a maker: a range that its holder hides, and one that is split among small makers.
_NOBODY = {"private", "ieee registration authority"}
#: Ranges whose holder has not changed in decades, and what its name must contain.
LANDMARKS = {"00000C": "Cisco", "005056": "VMware", "001B63": "Apple", "48A6B8": "Sonos",
             "D83ADD": "Raspberry Pi", "B89A2A": "Intel"}
_FEWEST_LARGE_RANGES = 35_000
_MOST_LOST = 0.05        # share of the old entries that may be missing in a new list


class NotTheList(Exception):
    """What was read is not IEEE's list, or not all of it."""


def _name(raw: str) -> str:
    """One line, single spaces, and "Xerox Corporation" for "XEROX CORPORATION"."""
    name = " ".join(raw.split("\n", 1)[0].split())
    return name.title() if name.isupper() else name


def _makers(rows: Iterable[Tuple[str, str]]) -> Dict[str, str]:
    table = {}
    for prefix, raw in rows:
        prefix, name = prefix.strip().upper(), _name(raw)
        if not re.fullmatch(r"[0-9A-F]{6}|[0-9A-F]{7}|[0-9A-F]{9}", prefix):
            continue
        if name and name.lower() not in _NOBODY and not int(prefix[1], 16) & 2:
            table[prefix] = name
    if not table:
        raise NotTheList("no line that names a maker")
    return table


def from_csv(text: str) -> Dict[str, str]:
    """One of IEEE's own files."""
    rows = list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))
    if not rows or not {"Assignment", "Organization Name"} <= set(rows[0]):
        raise NotTheList("not one of IEEE's files")
    return _makers((row["Assignment"] or "", row["Organization Name"] or "") for row in rows)


def from_json(text: str) -> Dict[str, str]:
    """{"000000": "XEROX CORPORATION\\nM/S 105-50C\\n…"}: the name is the first line."""
    return _makers(json.loads(text).items())


def read(path: Path) -> Dict[str, str]:
    text = gzip.decompress(path.read_bytes()).decode("utf-8")
    return dict(line.split("\t", 1) for line in text.split("\n") if line)  # type: ignore[misc]


def write(table: Dict[str, str], path: Path = TABLE) -> None:
    """Replace the table, unless the new one cannot be the whole list."""
    large = sum(1 for prefix in table if len(prefix) == 6)
    if large < _FEWEST_LARGE_RANGES:
        raise NotTheList(f"only {large} large ranges")
    for prefix, word in LANDMARKS.items():
        if word.lower() not in table.get(prefix, "").lower():
            raise NotTheList(f"{prefix} is {table.get(prefix, 'missing')!r}, not {word}")
    if path.exists():
        old = read(path)
        lost = len(old.keys() - table.keys())
        if lost > len(old) * _MOST_LOST:
            raise NotTheList(f"{lost} of {len(old)} entries are gone")
    text = "\n".join(f"{prefix}\t{name}" for prefix, name in sorted(table.items()))
    fresh = path.with_name(path.name + ".new")
    fresh.write_bytes(gzip.compress(text.encode("utf-8"), 9, mtime=0))
    fresh.replace(path)


def _download(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "NetSentinel build_oui_table"})
    with urllib.request.urlopen(request, timeout=120) as reply:
        return reply.read(64 << 20).decode("utf-8", errors="replace")


def main(argv: list[str]) -> int:
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("--csv", nargs="+", type=Path)
    ask.add_argument("--json", type=Path)
    args = ask.parse_args(argv)
    table: Dict[str, str] = {}
    if args.json:
        table = from_json(args.json.read_text(encoding="utf-8"))
    else:
        texts = [p.read_text(encoding="utf-8") for p in args.csv] if args.csv else map(_download, SOURCES)
        for text in texts:
            table.update(from_csv(text))
    before = read(TABLE) if TABLE.exists() else {}
    write(table)
    print(f"{len(table):,} ranges, {TABLE.stat().st_size // 1024} KB. "
          f"New: {len(table.keys() - before.keys()):,}, gone: {len(before.keys() - table.keys()):,}, "
          f"renamed: {sum(1 for k in table.keys() & before.keys() if table[k] != before[k]):,}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
