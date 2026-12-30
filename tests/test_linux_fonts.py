"""ui/linux_fonts.py: on Linux the texts are as wide as on Windows, and no sign is an empty box.

Seen on 2026-12-29 in the .deb on a clean Ubuntu 24.04: "ⓘ" in front of "Tips for Home" was a box. A stock Ubuntu desktop has
fonts with all signs. One with Noto Sans but without its symbol fonts lacks 27, among them "✗" and "⬡". And in the font of a
stock Ubuntu, whose numbers are 7 % wider than Windows', `Active Connections` showed port 44342 as "443…"."""
from __future__ import annotations

import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

import pytest

TTFont = pytest.importorskip("fontTools.ttLib").TTFont      # matplotlib brings it

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / "assets" / "fonts"
FONT = FOLDER / "netsentinel-signs.ttf"

#: Shown in colour, by the emoji font that every desktop has and the .deb asks for.
_EMOJI = "ℹ⏳⚡✅❌❓"


def _in_the_texts() -> set:
    """Every character of the app's texts, without the descriptions of functions."""
    found: set = set()
    files = [ROOT / "app.py"] + [f for folder in ("ui", "modules", "workers") for f in (ROOT / folder).rglob("*.py")]
    for file in files:
        tree = ast.parse(file.read_text(encoding="utf-8"))
        described = {id(node.body[0].value) for node in ast.walk(tree)
                     if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                     and node.body and isinstance(node.body[0], ast.Expr)}
        found.update(*(node.value for node in ast.walk(tree)
                       if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in described))
    return found


def _needs_our_font(char: str) -> bool:
    code = ord(char)
    if code <= 0x20CF or code >= 0x1F000 or char in _EMOJI:          # letters, "–", "…" · in colour
        return False
    if 0x2500 <= code <= 0x259F:                                     # lines and blocks: every typewriter font has them
        return False
    return unicodedata.category(char) not in ("Co", "Mn", "Cf")      # Windows' own window buttons · not to be seen


SIGNS = sorted(filter(_needs_our_font, _in_the_texts()))


def test_the_font_has_every_sign_of_the_app():
    """A new sign that is missing: name its block in tools/build_signs_font.py and run that."""
    assert set("ⓘ⎘⌕⧉✗⬡＋") <= set(SIGNS), "the search finds them"
    known = TTFont(FONT).getBestCmap()
    assert not [f"{char} U+{ord(char):04X}" for char in SIGNS if ord(char) not in known]


def test_the_font_holds_signs_only():
    """With letters in it, a desktop without the font that a text asks for could show all texts in this one."""
    known = TTFont(FONT).getBestCmap()
    assert not [chr(code) for code in known if code < 0x2000]


@pytest.mark.parametrize("licence, fonts, maker", [
    ("LICENSE-signs.txt", ["netsentinel-signs.ttf"], "Noto Project Authors"),
    ("LICENSE-Selawik.txt", ["selawk.ttf", "selawksb.ttf", "selawkb.ttf"], "Microsoft")])
def test_each_licence_goes_with_its_fonts(licence, fonts, maker):
    """The Open Font License asks for its text beside the font, and for the names of those who made it."""
    text = (FOLDER / licence).read_text(encoding="utf-8")
    assert "SIL OPEN FONT LICENSE Version 1.1" in text and maker in text
    for font in fonts:
        assert maker in TTFont(FOLDER / font)["name"].getDebugName(0)


def test_selawik_is_microsoft_s_own_file():
    """Its licence keeps the name for the original: a changed file would have to be called something else."""
    sums = {name: hashlib.sha256((FOLDER / name).read_bytes()).hexdigest()[:16] for name in ("selawk.ttf", "selawksb.ttf", "selawkb.ttf")}
    assert sums == {"selawk.ttf": "e9d98518d8ac2817", "selawksb.ttf": "0a9e9d0549a10f24", "selawkb.ttf": "f0db5e174a90e095"}


@pytest.fixture
def app():
    pytest.importorskip("PyQt6")
    from PyQt6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


#: On a desktop of its own, whose only font is DejaVu Sans. Qt draws picture 0, the empty box, for what no font has.
_DESKTOP = """
import json, sys
from PyQt6.QtGui import QFont, QFontInfo, QFontMetricsF, QTextLayout
from PyQt6.QtWidgets import QApplication, QLabel
from ui import linux_fonts, styles

def boxes():
    found = []
    for char in sys.argv[1]:
        layout = QTextLayout(char, QFont("Segoe UI"))
        layout.beginLayout(); layout.createLine(); layout.endLayout()
        if 0 in [number for run in layout.glyphRuns() for number in run.glyphIndexes()]:
            found.append(char)
    return found

app = QApplication([])
before = boxes()
linux_fonts.bring_along(app)
app.setStyleSheet(styles.get_app_qss())
label = QLabel("44342")
small = QLabel("1e:86:a8")
small.setStyleSheet("font-size: 11px;")
for text in (label, small):
    text.ensurePolished()
print(json.dumps({"before": before, "after": boxes(), "painted": QFontInfo(QFont("Segoe UI", 9)).family(),
                  "label": QFontInfo(label.font()).family(), "app": [QFontInfo(app.font()).family(), app.font().pointSize()],
                  "bold": QFontInfo(QFont("Segoe UI", 9, QFont.Weight.Bold)).bold(),
                  "colon": QFontMetricsF(small.font()).horizontalAdvance(":")}))
"""


@pytest.fixture(scope="module")
def few_fonts(tmp_path_factory):
    """What the app shows on a Linux desktop with few fonts."""
    if not sys.platform.startswith("linux"):
        pytest.skip("Windows and macOS have fonts of their own")
    pytest.importorskip("PyQt6")
    place = tmp_path_factory.mktemp("desktop")
    fonts = place / "fonts"
    fonts.mkdir()
    shutil.copy(Path(pytest.importorskip("matplotlib").get_data_path()) / "fonts" / "ttf" / "DejaVuSans.ttf", fonts)
    (place / "fonts.conf").write_text(f"<fontconfig><dir>{fonts}</dir><cachedir>{place}</cachedir></fontconfig>", encoding="utf-8")
    said = subprocess.run([sys.executable, "-c", _DESKTOP, "".join(SIGNS)], cwd=ROOT, text=True, capture_output=True, timeout=60,
                          env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "FONTCONFIG_FILE": str(place / "fonts.conf")})
    assert said.returncode == 0, said.stderr
    return json.loads(said.stdout.splitlines()[-1])


def test_no_sign_is_an_empty_box(few_fonts):
    assert set("ⓘ⎘⌕⧉＋") <= set(few_fonts["before"]) and few_fonts["after"] == []


def test_every_text_is_as_wide_as_on_windows(few_fonts):
    """Selawik has the widths of Segoe UI, for which every column and button was made."""
    assert few_fonts["painted"] == few_fonts["label"] == "Selawik" and few_fonts["bold"]
    assert few_fonts["app"] == ["Selawik", 9], "what Windows gives every app; GNOME gives 11 points"


def test_a_colon_keeps_its_room(few_fonts):
    """A desktop that wants full hinting made every letter as wide as whole pixels. A colon had one, so 1e:86:a8 was 1e86a8."""
    assert few_fonts["colon"] > 2


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_other_systems_keep_their_own_fonts(platform, monkeypatch):
    pytest.importorskip("PyQt6")
    from ui import linux_fonts
    monkeypatch.setattr(linux_fonts.sys, "platform", platform)
    monkeypatch.setattr(linux_fonts, "QFontDatabase", None)
    linux_fonts.bring_along(None)


def test_missing_fonts_stop_nothing(monkeypatch, tmp_path, caplog):
    pytest.importorskip("PyQt6")
    from PyQt6.QtGui import QFont
    from PyQt6.QtWidgets import QApplication
    from ui import linux_fonts
    app = QApplication.instance() or QApplication([])
    before = app.font()
    monkeypatch.setattr(linux_fonts.sys, "platform", "linux")
    monkeypatch.setattr(linux_fonts, "_folder", lambda: tmp_path)
    try:
        linux_fonts.bring_along(app)
        assert "selawk.ttf" in caplog.text
    finally:
        QFont.removeSubstitutions("Segoe UI")
        app.setFont(before)


def test_the_app_brings_them_before_its_first_window():
    main = next(node for node in ast.parse((ROOT / "app.py").read_text(encoding="utf-8")).body
                if isinstance(node, ast.FunctionDef) and node.name == "main")
    calls = [node for node in ast.walk(main) if isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute))]
    line_of = {(call.func.id if isinstance(call.func, ast.Name) else call.func.attr): call.lineno
               for call in sorted(calls, key=lambda call: -call.lineno)}
    assert line_of["QApplication"] < line_of["bring_along"] < line_of["QSplashScreen"]
