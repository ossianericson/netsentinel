"""
tests/test_no_legacy_nav.py — the pre-rail flat sidebar must not come back.

The flat QListWidget sidebar ("Pinned / Standard / Advanced / Security Audit /
Education / Extend") was kept alive, hidden, for many releases after the activity
rail replaced it. One skipped call (the tray-only early return in
restore_settings(), v2.7.1 Store) left it on screen beside an empty rail. It was
removed outright; these guards fail on any of its building blocks reappearing in
ui/, so a second copy of the nav can never be shown by accident (RULE-NAV2).

The runtime half (a built Dashboard holds no such widget, normal and tray-only
start) lives in tests/_startup_minimised_child.py, run via
tests/test_startup_show_sequence.py.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Each pattern is a building block of the removed flat sidebar. Word boundaries
# keep live rail names (_nav_add_rail_item, _nav_begin_section, ...) out.
_FORBIDDEN = {
    r"\b_nav_add_page\b": "flat-sidebar page registration",
    r"\b_nav_add_section\b": "flat-sidebar section header",
    r"\b_nav_add_subgroup\b": "flat-sidebar sub-group header",
    r"\b_nav_flat_panel\b": "flat-sidebar container panel",
    r"\b_nav_section_groups\b": "flat-sidebar collapse model",
    r"\b_nav_row_to_page\b": "flat-sidebar row -> page map",
    r"\b_NavAdminDelegate\b": "flat-sidebar item delegate",
    r"\bsideNav\b": "flat-sidebar objectName / QSS selector",
    r"\b_build_(home|standard)_nav\b": "second nav builder (RULE-NAV1)",
}


def _ui_sources() -> list[Path]:
    return sorted((ROOT / "ui").rglob("*.py"))


def test_no_flat_sidebar_building_blocks_in_ui():
    hits: list[str] = []
    for path in _ui_sources():
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for pattern, what in _FORBIDDEN.items():
                if re.search(pattern, line):
                    rel = path.relative_to(ROOT).as_posix()
                    hits.append(f"  {rel}:{lineno}: {what}: {line.strip()}")
    assert not hits, (
        "The pre-rail flat sidebar was removed — the rail (_build_pro_nav() in "
        "ui/nav/builder.py) is the only nav. Register pages with "
        "_nav_add_rail_item(); never rebuild a second sidebar (RULE-NAV2):\n"
        + "\n".join(hits)
    )


def test_guard_catches_a_reintroduced_sidebar():
    """Self-test: every forbidden pattern matches the shape it was written for."""
    samples = [
        'self._nav_add_page ("ℹ", "Network Info", net)',
        'self._nav_add_section("Standard", icon="◼")',
        'self._nav_add_subgroup("Discover", icon="🖥")',
        "self._nav_flat_panel = QWidget()",
        "for r in self._nav_section_groups:",
        "self._nav_row_to_page[row] = idx",
        "class _NavAdminDelegate(QStyledItemDelegate):",
        'self._nav.setObjectName("sideNav")',
        "def _build_standard_nav(self):",
    ]
    for pattern, sample in zip(_FORBIDDEN, samples):
        assert re.search(pattern, sample), (pattern, sample)
    for live in ("self._nav_add_rail_item(", "self._nav_begin_section(", "self._nav_sections"):
        assert not any(re.search(p, live) for p in _FORBIDDEN), live
