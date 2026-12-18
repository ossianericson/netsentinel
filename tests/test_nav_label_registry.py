"""
test_nav_label_registry.py — P1 nav label registry enforcement.

``ui/nav/labels.py`` is the single source of truth for every nav page label and
rail-section name. These gates keep it honest and kill the biggest recurring nav
bug class — a typo'd or renamed label that routes nowhere with no error
(RULE-NAV3 / RULE-NAV-RENAME):

  1. Registry parity — ``set(NavLabel)`` must equal the labels registered in
     ``_build_pro_nav()``; ``set(NavSection)`` must equal the
     ``_nav_begin_section()`` names. Add/remove a page there → add/remove its
     member here.
  2. Literal validation — every string literal handed to a nav router
     (``_nav_rail_go_to`` / ``_nav_set_scan_state`` / ``_nav_deep_link_go_to`` /
     ``navigate_requested.emit`` / ``navigate_to.emit``) must resolve to a
     ``NavLabel`` member or a ``SPECIAL_LABELS`` entry. Caught at test time
     instead of silently no-oping at runtime.
  3. Ratchets — the spec-named routers carry ZERO string literals (fully migrated
     to ``NavLabel``); ``navigate_to.emit`` literals may only decrease from the
     baseline. Migrate a literal → lower the baseline; never raise it
     (RULE-ENFORCE1).
  4. Variable targets — a label that reaches a router through a table, dict, loop
     or argument is traced back by ``_nav_target_tracer.py`` and checked too.
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
UI_DIR = ROOT / "ui"
# S3 root cause: this net used to walk UI_DIR only, so a dead nav label
# referenced from modules/ (every alert deep-link lives in
# modules/alert_engine_routing.py) or workers/ was invisible to it. Widened
# so the whole app, not just ui/, is covered.
LITERAL_SCAN_DIRS = (UI_DIR, ROOT / "modules", ROOT / "workers")
sys.path.insert(0, str(ROOT))

from ui.nav.labels import NavLabel, NavSection, KNOWN_LABELS  # noqa: E402 — needs ROOT on path

# Routers whose first positional arg is a nav label and that are fully migrated
# to NavLabel constants — their string-literal count must stay at zero.
# ``_nav_go_to`` is the thin wrapper that forwards to ``_nav_rail_go_to``.
_GOTO_FUNCS = frozenset(
    {"_nav_rail_go_to", "_nav_go_to", "_nav_set_scan_state", "_nav_deep_link_go_to"}
)

# navigate_to.emit(...) is the same bug class but a larger population still on
# string literals. Ratchet it down; never up. Lower this when you migrate sites.
_NAV_TO_EMIT_BASELINE = 40


def _iter_nav_literal_calls():
    """Yield (rel_path, lineno, router_kind, literal) for every nav-router call
    whose first positional arg is a string constant.

    ``router_kind`` is the function/attribute name: a member of ``_GOTO_FUNCS``,
    or ``"navigate_to"`` / ``"navigate_requested"`` for the signal emits.
    """
    for scan_dir in LITERAL_SCAN_DIRS:
        for path in sorted(scan_dir.rglob("*.py")):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8").lstrip("﻿"))
            except SyntaxError:
                continue  # tolerate a file mid-edit; other gates cover syntax
            rel = str(path.relative_to(ROOT))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or not node.args:
                    continue
                a0 = node.args[0]
                if not (isinstance(a0, ast.Constant) and isinstance(a0.value, str)):
                    continue
                fn = node.func
                if isinstance(fn, ast.Attribute) and fn.attr in _GOTO_FUNCS:
                    yield rel, node.lineno, fn.attr, a0.value
                elif (
                    isinstance(fn, ast.Attribute)
                    and fn.attr == "emit"
                    and isinstance(fn.value, ast.Attribute)
                    and fn.value.attr in ("navigate_to", "navigate_requested")
                ):
                    yield rel, node.lineno, fn.value.attr, a0.value


def _build_pro_nav_body() -> str:
    src = (UI_DIR / "nav" / "builder.py").read_text(encoding="utf-8")
    m = re.search(r"(    def _build_pro_nav\(.*?)(?=\n    def |\Z)", src, re.DOTALL)
    assert m, "_build_pro_nav not found in ui/nav/builder.py"
    return m.group(1)


def test_registry_matches_pro_nav_labels():
    """set(NavLabel) must equal the labels registered in _build_pro_nav()."""
    body = _build_pro_nav_body()
    registered = set(re.findall(r'_nav_add_rail_item\(\s*"([^"]+)"', body))
    members = {str(m) for m in NavLabel}
    assert registered == members, (
        "NavLabel is out of sync with _build_pro_nav():\n"
        f"  registered but no NavLabel member: {sorted(registered - members)}\n"
        f"  NavLabel member but not registered: {sorted(members - registered)}\n"
        "Every page registered via _nav_add_rail_item() needs a NavLabel member "
        "and vice-versa (dynamic plugin pages excepted — they carry string labels)."
    )


def test_registry_matches_pro_nav_sections():
    """set(NavSection) must equal the _nav_begin_section() names in _build_pro_nav()."""
    body = _build_pro_nav_body()
    registered = set(re.findall(r'_nav_begin_section\(\s*"([^"]+)"', body))
    members = {str(m) for m in NavSection}
    assert registered == members, (
        "NavSection is out of sync with _build_pro_nav():\n"
        f"  registered but no NavSection member: {sorted(registered - members)}\n"
        f"  NavSection member but not registered: {sorted(members - registered)}"
    )


def test_all_nav_literal_targets_are_known():
    """Every string literal routed through a nav router must be a real target.

    A literal that is neither a NavLabel member nor a SPECIAL_LABELS entry routes
    nowhere at runtime (RULE-NAV3). This is the compile-time typo catcher.
    """
    bad = [
        f"{rel}:{ln}  {kind}({lit!r})"
        for rel, ln, kind, lit in _iter_nav_literal_calls()
        if lit not in KNOWN_LABELS
    ]
    assert not bad, (
        "Nav-router calls target labels that are not NavLabel members "
        "(nor SPECIAL_LABELS) — these routes silently no-op at runtime (RULE-NAV3).\n"
        "Fix the label to a ui.nav.labels.NavLabel member, or register the page in "
        "_build_pro_nav() / add it to SPECIAL_LABELS:\n  " + "\n  ".join(bad)
    )


def test_goto_routers_have_no_string_literals():
    """The fully-migrated routers must carry no string-literal labels (baseline 0).

    Covers _nav_rail_go_to / _nav_set_scan_state / _nav_deep_link_go_to /
    navigate_requested.emit. New code must pass a NavLabel member.
    """
    offenders = [
        f"{rel}:{ln}  {kind}({lit!r})"
        for rel, ln, kind, lit in _iter_nav_literal_calls()
        if kind in _GOTO_FUNCS or kind == "navigate_requested"
    ]
    assert not offenders, (
        "String-literal nav labels reintroduced into fully-migrated routers "
        "(baseline is zero). Pass a ui.nav.labels.NavLabel member instead:\n  "
        + "\n  ".join(offenders)
    )


def test_navigate_to_emit_literal_ratchet():
    """navigate_to.emit(...) string literals may only decrease (RULE-ENFORCE1)."""
    count = sum(
        1 for _rel, _ln, kind, _lit in _iter_nav_literal_calls() if kind == "navigate_to"
    )
    assert count <= _NAV_TO_EMIT_BASELINE, (
        f"navigate_to.emit string-literal count rose to {count} "
        f"(baseline {_NAV_TO_EMIT_BASELINE}).\n"
        "Emit a ui.nav.labels.NavLabel member instead of a bare string. When you "
        "migrate existing sites, lower _NAV_TO_EMIT_BASELINE to match."
    )
    # Keep the baseline honest — ratchet down when fixes drop it well below.
    assert count > _NAV_TO_EMIT_BASELINE - 8, (
        f"navigate_to.emit literal count is {count}, well below baseline "
        f"{_NAV_TO_EMIT_BASELINE}. Lower _NAV_TO_EMIT_BASELINE to {count}."
    )


# ── Targets held in tables, dicts and variables ───────────────────────────────

def _discover_pages():
    from ui.pages.discover_data import _FEATURES
    return [f.get("page") for f in _FEATURES]


def _suggestion_targets():
    import modules.suggestion_engine as engine
    tree = ast.parse(Path(engine.__file__).read_text(encoding="utf-8"))
    literal = [v.value for n in ast.walk(tree) if isinstance(n, ast.Dict)
               for k, v in zip(n.keys, n.values)
               if getattr(k, "value", None) == "target" and isinstance(v, ast.Constant)]
    return literal


def _protocol_pages():
    from ui.pages.protocol_viz_page import _PROTOCOL_CONTEXT
    return [nav_label for _why, _wrong, nav_label in _PROTOCOL_CONTEXT.values()]


def _troubleshoot_targets():
    from ui.pages.troubleshoot_page import _TILES
    return [arg for _l, _d, _i, action, arg, _c in _TILES if action == "navigate"]


def _health_condition_pages():
    import modules.app_health_catalogue as catalogue
    tree = ast.parse(Path(catalogue.__file__).read_text(encoding="utf-8"))
    return [k.value.value for n in ast.walk(tree) if isinstance(n, ast.Call)
            for k in n.keywords if k.arg == "cta_label"]


def _grade_coverage_targets():
    from ui.widgets.grade_coverage_box import _GROUPS
    return [target for *_rest, target in _GROUPS]


def _tour_pages():
    from ui.guided_tour import _STEPS
    return [step.page for step in _STEPS]


#: Nav calls the tracer cannot follow, each with the table its target comes from.
_UNTRACED_TABLES = {
    "ui/guided_tour.py::_go": _tour_pages,
    "ui/pages/discover_page.py::_make_card": _discover_pages,
    "ui/pages/home_data_mixin.py::_make_search_result_row": _discover_pages,
    "ui/pages/home_suggestions.py::_render_next_step": _suggestion_targets,
    "ui/pages/protocol_viz_page.py::_on_context_navigate": _protocol_pages,
    "ui/pages/troubleshoot_page.py::_make_tile": _troubleshoot_targets,
    "ui/widgets/app_health_strip.py::__init__": _health_condition_pages,
    "ui/widgets/grade_coverage_box.py::_make_row": _grade_coverage_targets,
}

#: Nav calls that only pass on a label checked elsewhere, or one that exists only at runtime.
_PASS_THROUGH = {
    "ui/nav/builder.py::_nav_deep_link_go_to": "forwards its argument to _nav_rail_go_to",
    "ui/nav/builder.py::_on_overview_navigate": "slot for navigate_to; the emits are checked",
    "ui/nav/builder.py::_nav_finalize_rail": "pinned labels, taken from registered pages",
    "ui/nav/builder.py::_rebuild_nav_for_mode": "the current page if registered, else Home",
    "ui/nav/builder.py::_restore_scan_registry": "keys of the saved scan registry",
    "ui/nav/builder.py::_check_and_stale_registry": "keys of the live scan registry",
    "ui/nav/builder.py::_replay_recent_action": "page= of _record_recent_action(), checked below",
    "ui/nav/builder.py::_on_modem_tile_clicked": "a plugin page's own label",
    "ui/plugin_page_mixin.py::_on_plugin_page_added": "the plugin page it just registered",
    "ui/pages/hardware_browse_mixin.py::_build_detect_row": "a plugin page's own label",
}


def _variable_nav_calls():
    from tests._nav_target_tracer import NavTargetTracer
    return list(NavTargetTracer(ROOT, LITERAL_SCAN_DIRS, _GOTO_FUNCS).variable_calls())


def test_variable_nav_targets_are_known():
    """Labels reaching a nav call through a table, dict, loop or argument must be real pages too.

    "Availability" and "Risk Score" (Network Grade panel), "Logs" and "Service Monitor"
    (Settings > Active Integrations) were all dead links the literal scan could not see.
    """
    calls = _variable_nav_calls()
    assert sum(bool(c.labels) for c in calls) >= 20, "the tracer stopped finding targets"
    bad = [f"{c.where} (line {c.lineno})  {c.expr}: {sorted(c.labels - KNOWN_LABELS)}"
           for c in calls if c.labels - KNOWN_LABELS]
    bad += [f"{where}: {sorted(dead)}" for where, labels in _UNTRACED_TABLES.items()
            if (dead := {str(t) for t in labels() if t} - KNOWN_LABELS)]
    assert not bad, "Nav targets that open no page:\n  " + "\n  ".join(bad)


def test_every_variable_nav_call_is_accounted_for():
    """A nav call the tracer cannot follow must name its table, or say why it needs none.

    Prefer a shape the tracer follows over a new entry here.
    """
    untraced = {c.where for c in _variable_nav_calls() if not c.traced}
    listed = set(_UNTRACED_TABLES) | set(_PASS_THROUGH)
    assert not untraced - listed, (
        f"Nav calls with an untraceable target: {sorted(untraced - listed)}")
    assert not listed - untraced, (
        f"Now traced, or gone — remove from the lists above: {sorted(listed - untraced)}")


def test_recent_action_pages_are_known():
    pages = [k.value for d in LITERAL_SCAN_DIRS for p in d.rglob("*.py")
             for n in ast.walk(ast.parse(p.read_text(encoding="utf-8-sig")))
             if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "_record_recent_action"
             for k in n.keywords if k.arg == "page"]
    assert pages and all(isinstance(p, ast.Constant) and p.value in KNOWN_LABELS for p in pages)


# ── Alt+N quick-jump shortcuts (doc audit 2026-12-13: Alt+1 routed to "Overview",
#    which is not a page label, so the shortcut silently did nothing) ────────────

_ALT_RE = re.compile(r"^Alt\s*\+\s*\d")


def _alt_shortcut_labels() -> list[tuple[str, str]]:
    """(where, label) for every Alt+N quick-jump target written in the UI:
    the shortcut loop in dashboard.py, the palette's _PAGE_SHORTCUTS dict, and the
    ("Alt+N", label) rows of the shortcut reference tables."""
    from ui.nav.labels import NavLabel
    found: list[tuple[str, str]] = []

    def _value(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "L":
            return NavLabel[node.attr].value
        return None

    for rel in ("ui/dashboard.py", "ui/nav/builder.py", "ui/help_tab.py"):
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            # for _i, _lbl in enumerate([...], 1): ... QKeySequence(f"Alt+{_i}")
            if isinstance(node, ast.For) and isinstance(node.iter, ast.Call) \
                    and getattr(node.iter.func, "id", "") == "enumerate" \
                    and "Alt+" in ast.unparse(node):
                for el in getattr(node.iter.args[0], "elts", []):
                    found.append((f"{rel} Alt loop", _value(el)))
            # _PAGE_SHORTCUTS = {"Label": "Alt+1", ...}
            if isinstance(node, ast.Dict):
                for k, v in zip(node.keys, node.values):
                    if isinstance(k, ast.Constant) and k.value == "shortcut":
                        continue  # a palette action row ({"label": ..., "shortcut": "Alt+3"}), not a page key
                    if isinstance(v, ast.Constant) and isinstance(v.value, str) and _ALT_RE.match(v.value):
                        found.append((f"{rel} {v.value}", _value(k)))
            # ("Alt+1", "Overview") / ("Alt + 1", "Jump to Overview")
            if isinstance(node, ast.Tuple) and len(node.elts) == 2:
                a, b = node.elts
                if isinstance(a, ast.Constant) and isinstance(a.value, str) and _ALT_RE.match(a.value):
                    label = _value(b)
                    if label is not None:
                        label = label.removeprefix("Jump to ")
                    found.append((f"{rel} {a.value}", label))
    return found


def test_alt_quick_jump_targets_are_real_pages():
    from ui.nav.labels import NavLabel
    labels = {m.value for m in NavLabel}
    found = _alt_shortcut_labels()
    assert len(found) >= 15, f"scanner found too few Alt+N entries: {found}"
    bad = [f"{where}: {label!r}" for where, label in found if label not in labels]
    assert not bad, "Alt+N shortcuts that name no page (they do nothing):\n  " + "\n  ".join(bad)
