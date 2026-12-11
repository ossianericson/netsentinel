"""test_rgba_token_consumers.py — an rgba() colour must never reach QColor or matplotlib (RULE 10).

MECHANISM:
Several theme tokens are ``rgba(...)`` strings in at least one theme (``BORDER`` is
``rgba(255,255,255,0.08)`` in Midnight Pro), and ``alpha()`` returns one too. Qt
stylesheets parse ``rgba()``; nothing else here does:

- ``QColor("rgba(...)")`` is an *invalid* colour and paints opaque **black** — silently,
  and only in the theme where the token is rgba.
- matplotlib raises ``ValueError: Invalid RGBA argument``.

So these values are QSS-only. A translucent ``QColor`` is built from a plain-hex token
plus ``setAlpha()``; a chart edge uses the plain-hex ``CHART_SPINE``.

The token list is read from both theme dicts at test time, so a token that becomes
``rgba()`` later is covered without editing this file. ``test_guard_flags_every_shape``
feeds the scan one sample of each known shape, so a blind spot fails the suite.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent

# Everything that imports theme tokens. modules/ cannot (ARCH RULE 1: no PyQt there).
SCAN_DIRS = ("ui", "workers", "plugins")
SCAN_FILES = ("app.py", "cli.py", "svc.py")
EXCLUDE = {ROOT / "ui" / "styles.py"}   # defines the tokens and alpha() itself

_QT_COLOUR_CTORS = {"QColor", "QPen", "QBrush"}
# matplotlib colour setters whose positional arguments are colours.
_MPL_COLOUR_SETTERS = {"set_color", "set_facecolor", "set_edgecolor", "set_ec", "set_fc"}
# matplotlib colour keywords — also inside dict(...) / {...} for annotate(bbox=...).
_MPL_COLOUR_KW = {"color", "c", "ec", "edgecolor", "facecolor", "fc", "colors", "mec", "mfc",
                  "markeredgecolor", "markerfacecolor"}
# Calls whose colour keywords feed a stylesheet, where rgba() is valid.
_QSS_SINKS = re.compile(r"^(qss_\w+|themed_ss|setStyleSheet)$")


def rgba_tokens() -> set[str]:
    """Every theme token that is an rgba() string in at least one theme."""
    from ui import styles

    out: set[str] = set()
    for theme in (styles._ARCTIC_CLEAN, styles._DARK_PRO):
        out |= {k for k, v in theme.items() if isinstance(v, str) and v.strip().startswith("rgba(")}
    return out


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return ""


class _Scan:
    def __init__(self, tokens: set[str]):
        self.tokens = tokens
        self.tainted_names: set[str] = set()

    def taint(self, node: ast.AST) -> str | None:
        """Why ``node`` evaluates to an rgba() string, or None."""
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and (n.id in self.tokens or n.id in self.tainted_names):
                return n.id
            if isinstance(n, ast.Attribute) and (n.attr in self.tokens or n.attr in self.tainted_names):
                return n.attr
            if isinstance(n, ast.Call) and _call_name(n.func) == "alpha":
                return "alpha()"
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.lstrip().startswith("rgba("):
                return "'rgba(...)'"
        return None

    def run(self, source: str) -> list[tuple[int, str]]:
        tree = ast.parse(source)
        # Follow a token through `c = BORDER` / `_EDGES = {"x": BORDER}` (two passes for chains).
        for _ in range(2):
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign) and self.taint(node.value):
                    for target in node.targets:
                        for n in ast.walk(target):
                            if isinstance(n, ast.Name):
                                self.tainted_names.add(n.id)
                            elif isinstance(n, ast.Attribute):
                                self.tainted_names.add(n.attr)

        hits: list[tuple[int, str]] = []
        for node in ast.walk(tree):
            candidates: list[ast.AST] = []
            if isinstance(node, ast.Call):
                fn = _call_name(node.func)
                if _QSS_SINKS.match(fn):
                    continue
                if fn in _QT_COLOUR_CTORS or fn in _MPL_COLOUR_SETTERS:
                    candidates += node.args
                candidates += [k.value for k in node.keywords if k.arg in _MPL_COLOUR_KW]
            elif isinstance(node, ast.Dict):   # annotate(bbox={"ec": BORDER})
                candidates += [v for k, v in zip(node.keys, node.values)
                               if isinstance(k, ast.Constant) and k.value in _MPL_COLOUR_KW]
            for arg in candidates:
                why = self.taint(arg)
                if why:
                    hits.append((node.lineno, f"{why} in {ast.unparse(node)[:80]}"))
                    break
        return hits


def find_rgba_consumers(source: str, tokens: set[str]) -> list[tuple[int, str]]:
    return _Scan(tokens).run(source)


def _scanned_files() -> list[Path]:
    files: list[Path] = []
    for d in SCAN_DIRS:
        files.extend(sorted((ROOT / d).rglob("*.py")))
    files.extend(ROOT / f for f in SCAN_FILES if (ROOT / f).is_file())
    return [p for p in files if p not in EXCLUDE]


def test_no_rgba_colour_reaches_qcolor_or_matplotlib():
    tokens = rgba_tokens()
    offenders: list[str] = []
    for path in _scanned_files():
        for lineno, what in find_rgba_consumers(path.read_text(encoding="utf-8-sig"), tokens):
            offenders.append(f"{path.relative_to(ROOT).as_posix()}:{lineno}  {what}")

    assert not offenders, (
        "an rgba() colour reaches QColor/QPen/QBrush or matplotlib — QColor paints it "
        "opaque black, matplotlib raises ValueError (RULE 10). Use a plain-hex token "
        "(CHART_SPINE for edges) and, for translucency, `c = QColor(HEX); c.setAlpha(N)`. "
        "If the call really feeds a stylesheet, add its name to _QSS_SINKS. Offenders:\n  "
        + "\n  ".join(offenders)
    )


def test_rgba_token_list_is_live():
    """The scan must have tokens to look for — an empty set would pass vacuously."""
    tokens = rgba_tokens()
    assert "BORDER" in tokens
    assert "CHART_SPINE" not in tokens, "CHART_SPINE is the plain-hex QColor-safe edge colour"


_SAMPLE_TOKENS = {"BORDER", "CARD_BORDER", "AMBER_BG", "GREEN_BG"}

_BAD_SAMPLES = {
    "QColor(token)": "p.setPen(QColor(_s.BORDER))",
    "QPen(QColor(token))": "p.setPen(QPen(QColor(BORDER)))",
    "QColor(alpha())": "QBrush(QColor(alpha(RED, 0x22)))",
    "QColor(rgba literal)": 'QColor("rgba(1,2,3,0.5)")',
    "matplotlib set_color": "ax.spines['left'].set_color(BORDER)",
    "matplotlib set_facecolor": "fig.patch.set_facecolor(CARD_BORDER)",
    "matplotlib color=": "ax.plot(x, y, color=_s.GREEN_BG)",
    "annotate bbox=dict(ec=)": "ax.annotate('x', xy=(0, 0), bbox=dict(ec=BORDER))",
    "annotate bbox={'ec':}": "ax.annotate('x', xy=(0, 0), bbox={'ec': BORDER})",
    "through a local": "c = _s.BORDER\np.setPen(QColor(c))",
    "through a dict": "_EDGE = {'warn': AMBER_BG}\np.setBrush(QColor(_EDGE[k]))",
}

_GOOD_SAMPLES = {
    "QColor(plain-hex chart token)": "p.setPen(QColor(_s.CHART_SPINE))",
    "setAlpha on a plain-hex token": "c = QColor(_s.RED)\nc.setAlpha(0x22)",
    "rgba token in a stylesheet": 'w.setStyleSheet(f"border:1px solid {BORDER};")',
    "rgba token into a qss_ recipe": "w.setStyleSheet(qss_frame(border=_s.BORDER, color=_s.AMBER_BG))",
    "alpha() into a stylesheet": 'w.setStyleSheet(f"background:{alpha(RED, 0x22)};")',
}


@pytest.mark.parametrize("src", _BAD_SAMPLES.values(), ids=list(_BAD_SAMPLES))
def test_guard_flags_every_shape(src):
    assert find_rgba_consumers(src, _SAMPLE_TOKENS), f"guard blind spot — not flagged:\n{src}"


@pytest.mark.parametrize("src", _GOOD_SAMPLES.values(), ids=list(_GOOD_SAMPLES))
def test_guard_passes_correct_code(src):
    assert not find_rgba_consumers(src, _SAMPLE_TOKENS), f"false positive:\n{src}"
