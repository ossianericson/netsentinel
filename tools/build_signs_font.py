#!/usr/bin/env python3
"""
Make assets/fonts/netsentinel-signs.ttf: the signs that the app draws as characters, for Linux (ui/linux_fonts.py).

    python tools/build_signs_font.py                 from the page of the Noto fonts
    python tools/build_signs_font.py --from FOLDER   from files downloaded before

By hand, when the app uses a sign of a block that is not in BLOCKS (tests/test_linux_fonts.py says so). Neither the
app nor its build downloads anything. The Noto fonts are under the Open Font License: parts of them may be passed on, with
the licence beside them (assets/fonts/LICENSE-signs.txt).
"""
from __future__ import annotations

import argparse
import hashlib
import io
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional

from fontTools import merge, subset
from fontTools.ttLib import TTFont

FONT = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "netsentinel-signs.ttf"
NAME = "NetSentinel Signs"

#: Where two of them have a sign, the first one counts.
SOURCES = {"NotoSansSymbols2-Regular.ttf": "c4a0a80f0041ce4be81e2478faad22776d23edb98ae3f0d19bd37044820ecf9d",
           "NotoSansSymbols-Regular.ttf": "d0e98e9a2c046594c5021437273943be7e79e0fd980fde125279e22302212595",
           "NotoSansMath-Regular.ttf": "d51afd5739c7ba6c44fcab35a88160e25dfb69a2d4ad0bd99533f8d894af1f96"}
_PAGE = ("https://raw.githubusercontent.com/notofonts/notofonts.github.io/e0ddd89f2ace818daaa29029b6f19374b8ce4d77"
         "/fonts/{family}/hinted/ttf/{file}")

#: Whole blocks of Unicode, so that the next sign is there already. Lines and blocks (2500 to 259F) are in every typewriter font.
BLOCKS = [(0x2190, 0x23FF),          # arrows, mathematics, technical
          (0x2460, 0x24FF),          # in circles
          (0x25A0, 0x27BF),          # shapes, symbols, dingbats
          (0x27F0, 0x28FF),          # more arrows, Braille
          (0x2900, 0x297F), (0x29C0, 0x29FF), (0x2B00, 0x2BFF)]
#: Wide forms, which only Chinese and Japanese fonts have, and the plain sign that stands in for each.
WIDE = {0xFF0B: "+", 0xFF08: "(", 0xFF09: ")"}


def _read(folder: Optional[Path]) -> List[TTFont]:
    fonts = []
    for file, digest in SOURCES.items():
        if folder:
            data = (folder / file).read_bytes()
        else:
            with urllib.request.urlopen(_PAGE.format(family=file.split("-")[0], file=file), timeout=60) as answer:
                data = answer.read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise SystemExit(f"{file} is not the file that this was made with")
        fonts.append(TTFont(io.BytesIO(data)))
    return fonts


def _part(font: TTFont, codes: List[int]) -> TTFont:
    options = subset.Options(layout_features=[], hinting=False, notdef_outline=True)
    options.drop_tables += ["GSUB", "GPOS", "GDEF", "MATH", "vhea", "vmtx"]
    cutter = subset.Subsetter(options)
    cutter.populate(unicodes=codes)
    cutter.subset(font)
    return font


def make(fonts: List[TTFont]) -> TTFont:
    wanted = {code for first, last in BLOCKS for code in range(first, last + 1)} | {ord(plain) for plain in WIDE.values()}
    makers = list(dict.fromkeys(font["name"].getDebugName(0) for font in fonts))
    licence, where = (fonts[0]["name"].getDebugName(number) for number in (13, 14))
    day = fonts[0]["head"].modified
    with tempfile.TemporaryDirectory() as folder:
        parts = []
        for number, font in enumerate(fonts):
            codes = sorted(wanted & set(font.getBestCmap()))
            wanted -= set(codes)
            parts.append(f"{folder}/{number}.ttf")
            _part(font, codes).save(parts[-1])
        whole = merge.Merger().merge(parts)

    glyphs: Dict[int, str] = whole.getBestCmap()
    glyphs.update({wide: glyphs[ord(plain)] for wide, plain in WIDE.items()})
    for plain in WIDE.values():
        del glyphs[ord(plain)]                          # nothing that a text could be written with
    for table in whole["cmap"].tables:
        table.cmap = {code: name for code, name in glyphs.items() if code <= 0xFFFF or table.format == 12}

    whole["name"].names = []
    for number, text in ((0, " · ".join(makers)), (1, NAME), (2, "Regular"), (3, NAME + " 1"), (4, NAME), (5, "Version 1.0"),
                         (6, NAME.replace(" ", "")), (13, licence), (14, where)):
        whole["name"].setName(text, number, 3, 1, 0x409)
    whole["OS/2"].achVendID = "    "                    # not Google's any more
    whole.recalcTimestamp = False                       # the same files give the same font
    whole["head"].created = whole["head"].modified = day
    # As high as an ordinary text font: a line of text does not move apart when a sign is in it.
    head, os2 = whole["hhea"], whole["OS/2"]
    head.ascent, head.descent, head.lineGap = 930, -240, 0
    os2.sTypoAscender, os2.sTypoDescender, os2.sTypoLineGap, os2.usWinAscent, os2.usWinDescent = 930, -240, 0, 930, 240
    return whole


def main() -> None:
    parser = argparse.ArgumentParser(description="Make the font with the app's signs, for Linux.")
    parser.add_argument("--from", dest="folder", type=Path, help="a folder with the three Noto fonts")
    font = make(_read(parser.parse_args().folder))
    FONT.parent.mkdir(parents=True, exist_ok=True)
    font.save(FONT)
    print(f"{FONT}: {len(font.getBestCmap())} signs, {FONT.stat().st_size / 1000:.0f} KB")


if __name__ == "__main__":
    sys.exit(main())
