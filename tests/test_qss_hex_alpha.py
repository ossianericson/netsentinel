"""test_qss_hex_alpha.py — enforcement guard against 8-digit-hex alpha (RULE-QSS2).

MECHANISM (why this matters):
Qt parses an 8-digit hex colour as ``#AARRGGBB`` (alpha FIRST), not the CSS
``#RRGGBBAA`` (alpha LAST) that the syntax visually suggests — in stylesheets and in
``QColor("#...")`` alike. So writing ``f"background:{ACCENT}22"`` — intending "the
accent colour at ~13% opacity" — produces ``#0078D422``, which Qt reads as
``alpha=0x00, r=0x78, g=0xD4, b=0x22`` → a FULLY TRANSPARENT green, i.e. nothing
renders. Worse, a colour whose first byte is high renders opaque and wrong:
``{AMBER}22`` → ``#F59E0B22`` → ``alpha=0xF5, rgb=(158,11,34)`` = an opaque dark
crimson. That is how the home "live challenge" banner (July 2026) and the hardware
device banner (December 2026) shipped as solid red bars instead of translucent amber.

WHY AN AST SCAN, NOT A REGEX:
The first version of this guard was a line regex for ``{NAME}NN``. It could not see
``{getattr(_s, cn)}22`` or ``_s.RED + "22"``, and five sites shipped past it. This
scan looks at the syntax tree, so the shape of the colour expression does not matter.
``test_guard_flags_every_shape`` feeds it one sample of every known shape — a new
blind spot fails the suite instead of hiding.

CORRECT PATTERN — ``alpha()`` from ui/styles.py emits a proper ``rgba(r,g,b,a)``
string, or use a pre-defined ``*_BG`` token. ``QColor`` cannot parse ``rgba()``, so
build the colour and set its alpha:

    from ui.styles import alpha, AMBER, AMBER_BG
    w.setStyleSheet(f"background:{alpha(ACCENT, 0x22)};")   # translucent accent
    w.setStyleSheet(f"background:{AMBER_BG};")              # named translucent amber
    c = QColor(RED); c.setAlpha(0x22)                       # translucent QColor

The dynamic half of this guard — every widget stylesheet of a fully built Dashboard,
in both themes — is ``tests/test_theme_switch_deferred.py::
test_no_widget_stylesheet_holds_8_digit_hex``.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent

# Everything that can hand a colour string to Qt. modules/ is left out on purpose: it
# imports no PyQt (ARCH RULE 1), and its HTML/CSS and matplotlib consumers read
# #RRGGBBAA alpha-LAST, so an appended alpha there is correct.
SCAN_DIRS = ("ui", "workers", "plugins")
SCAN_FILES = ("app.py", "cli.py", "svc.py")

# ui/styles.py hosts alpha() and documents the antipattern on purpose.
EXCLUDE = {ROOT / "ui" / "styles.py"}

# Two hex digits of one case — colour alphas are written "22", "88", "aa", "FF"; a
# mixed-case pair such as the unit "dB" is not one — then a QSS delimiter or the end.
_ALPHA = r"(?:[0-9a-f]{2}|[0-9A-F]{2})(?=$|[;\s\"')])"
_ALPHA_SUFFIX = re.compile("^" + _ALPHA)
# A placeholder in a plain template string: "{TOKEN}", "{}" or "%s", then an alpha.
_TEMPLATE_ALPHA = re.compile(r"(?:\{(?:[A-Za-z_][\w.]*)?\}|%s)" + _ALPHA)
_HEX_FORMAT_SPEC = re.compile(r"^0?2[xX]$")


def _is_str(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _spec_text(spec: ast.AST) -> str:
    if isinstance(spec, ast.JoinedStr):
        return "".join(v.value for v in spec.values if _is_str(v))
    return ""


def find_hex_alpha_appends(source: str) -> list[tuple[int, str]]:
    """Every place in ``source`` that appends a hex alpha to a colour, as (line, shape)."""
    hits: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.JoinedStr):
            # f"...{<any expression>}22..." and f"...{colour}{a:02x}..."
            for a, b in zip(node.values, node.values[1:]):
                if not isinstance(a, ast.FormattedValue) or a.format_spec is not None:
                    continue
                if _is_str(b) and _ALPHA_SUFFIX.match(b.value):
                    hits.append((node.lineno, f"{{{ast.unparse(a.value)}}}{b.value[:2]}"))
                elif (isinstance(b, ast.FormattedValue) and b.format_spec is not None
                      and _HEX_FORMAT_SPEC.match(_spec_text(b.format_spec))):
                    hits.append((node.lineno, f"{{{ast.unparse(a.value)}}}{{…:02x}}"))
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            # <colour expression> + "22"
            if _is_str(node.right) and _ALPHA_SUFFIX.match(node.right.value):
                hits.append((node.lineno, f"{ast.unparse(node.left)} + {node.right.value[:2]!r}"))
        elif _is_str(node):
            # themed_ss() / .format() / %-format templates: "{TOKEN}22", "{}22", "%s22"
            for m in _TEMPLATE_ALPHA.finditer(node.value):
                hits.append((node.lineno, m.group(0)))
    return hits


def _scanned_files() -> list[Path]:
    files: list[Path] = []
    for d in SCAN_DIRS:
        files.extend(sorted((ROOT / d).rglob("*.py")))
    files.extend(ROOT / f for f in SCAN_FILES if (ROOT / f).is_file())
    return [p for p in files if p not in EXCLUDE]


def test_no_hex_alpha_append_anywhere():
    offenders: list[str] = []
    for path in _scanned_files():
        for lineno, shape in find_hex_alpha_appends(path.read_text(encoding="utf-8-sig")):
            offenders.append(f"{path.relative_to(ROOT).as_posix()}:{lineno}  {shape}")

    assert not offenders, (
        "8-digit-hex alpha — Qt parses these as #AARRGGBB (alpha-first), in QSS and "
        "QColor() alike, so the colour is scrambled (usually invisible or a wrong "
        "opaque hue). In a stylesheet replace `{COLOUR}NN` with "
        "`{alpha(COLOUR, 0xNN)}` (from ui.styles) or a named `*_BG` token; for a "
        "QColor use `c = QColor(COLOUR); c.setAlpha(0xNN)`. Offenders:\n  "
        + "\n  ".join(offenders)
    )


# One sample of every shape an appended alpha has taken or could take. If the scan
# stops seeing any of them, the guard has a blind spot again.
_BAD_SAMPLES = {
    "f-string, bare name": 'f"background:{AMBER}22;"',
    "f-string, attribute": 'f"background:{_s.AMBER}22;"',
    "f-string, getattr() call": 'f"background:{getattr(_s, cn)}22;"',
    "f-string, uppercase alpha": 'f"background:{c}AA;"',
    "f-string, end of string": 'f"border-color:{c}88"',
    "f-string, before a quote in the QSS": "f\"border:1px solid {c}44'\"",
    "f-string, inside QColor()": 'QColor(f"{c}88")',
    "f-string, alpha from a :02x spec": 'f"background:{c}{a:02x};"',
    "concatenation": '_s.RED + "22"',
    "concatenation into QColor()": 'QColor(self._colour + "88")',
    "concatenation mid-stylesheet": '"background:" + AMBER + "22;"',
    "themed_ss template": '"QFrame {{ background:{AMBER}22; }}"',
    ".format() template": '"background:{}22;".format(c)',
    "%-format template": '"background:%s22;" % c',
}

_GOOD_SAMPLES = {
    "alpha() helper": 'f"background:{alpha(AMBER, 0x22)};"',
    "setAlpha()": "c = QColor(RED); c.setAlpha(0x22)",
    "plain colour": 'f"color:{AMBER};"',
    "pixel size": 'f"font-size:{n}px;"',
    "decibel unit": 'f"{snr}dB"',
    "number then a spaced unit": 'f"{n} ms"',
    "hex triplet built from :02X specs": 'f"#{r:02X}{g:02X}{b:02X}"',
    "OUI built from a :02x spec": 'f"{first:02x}{bssid[2:8]}"',
    "themed_ss template, plain token": '"QFrame {{ background:{AMBER_BG}; }}"',
}


@pytest.mark.parametrize("src", _BAD_SAMPLES.values(), ids=list(_BAD_SAMPLES))
def test_guard_flags_every_shape(src):
    assert find_hex_alpha_appends(src), f"guard blind spot — not flagged: {src}"


@pytest.mark.parametrize("src", _GOOD_SAMPLES.values(), ids=list(_GOOD_SAMPLES))
def test_guard_passes_correct_code(src):
    assert not find_hex_alpha_appends(src), f"false positive: {src}"


def test_guard_scans_the_qt_facing_tree():
    """The scan must cover ui/ — an empty file list would pass vacuously."""
    scanned = {p.relative_to(ROOT).as_posix() for p in _scanned_files()}
    assert "ui/pages/plugin_device_page.py" in scanned
    assert "ui/widgets/home_widgets.py" in scanned
    assert "app.py" in scanned
    assert "ui/styles.py" not in scanned


def test_alpha_helper_emits_rgba():
    from ui.styles import alpha
    # int 0-255 alpha
    assert alpha("#F59E0B", 0x22) == "rgba(245,158,11,0.133)"
    # float 0-1 alpha
    assert alpha("#0078D4", 0.12) == "rgba(0,120,212,0.120)"
    # full opacity
    assert alpha("#2E7D32", 255) == "rgba(46,125,50,1.000)"


def test_alpha_helper_passes_through_non_hex():
    from ui.styles import alpha
    # rgba() tokens (e.g. BORDER) cannot take layered alpha — returned unchanged.
    assert alpha("rgba(255,255,255,0.08)", 0x22) == "rgba(255,255,255,0.08)"
