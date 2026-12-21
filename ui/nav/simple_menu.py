"""Simple menu: the everyday tools first, everything else one click away (trust week, session 7).

Owner's rule: it must make the app easy for non-technical users and NEVER hide
anything from technical ones. So this only re-orders the rail: the everyday pages
move into one "Everyday" section at the top and every other page stays in its own
section below a "MORE TOOLS" divider. No page is removed or renamed — pins, the
command palette and deep links are keyed by page label and keep working.

Off by default. Chosen on the last step of the first-run tour or in
Settings → Display; an existing install that never answers keeps the full menu.
"""
from __future__ import annotations

from PyQt6.QtCore import QSettings

from ui.nav.labels import NavLabel as L

SETTING_KEY = "ui/simple_menu"
SECTION_NAME = "Everyday"
SECTION_ICON = "home"   # distinct from Getting Started's "grid"

#: The jobs most people open NetSentinel for, in the order they usually need them.
EVERYDAY_PAGES: tuple[str, ...] = (
    L.HOME,
    L.WHATS_WRONG,
    L.DEVICES,
    L.SPEED_TEST,
    L.NETWORK_MAP,
    L.WIFI_NETWORKS,
    L.SECURITY_OVERVIEW,
    L.NETWORK_HEALTH_REPORT,
)


def is_enabled() -> bool:
    return QSettings("NetSentinel", "NetSentinel").value(SETTING_KEY, False, type=bool)


def set_enabled(on: bool) -> None:
    QSettings("NetSentinel", "NetSentinel").setValue(SETTING_KEY, bool(on))


def apply(sections: list) -> list:
    """Return *sections* with the everyday pages moved into a first section.

    ``sections`` is the rail's list of ``{"name", "icon", "entries"}`` dicts, whose
    entries carry ``.label``. Every entry appears exactly once in the result, in its
    original section unless it is an everyday page. Sections left empty are dropped
    (their pages all moved up). The input is not modified.
    """
    by_label = {e.label: e for s in sections for e in s["entries"]}
    everyday = [by_label[lbl] for lbl in EVERYDAY_PAGES if lbl in by_label]
    moved = {e.label for e in everyday}
    rest = []
    for s in sections:
        kept = [e for e in s["entries"] if e.label not in moved]
        if kept:
            rest.append({**s, "entries": kept})
    if not everyday:
        return [dict(s) for s in sections]
    return [{"name": SECTION_NAME, "icon": SECTION_ICON, "entries": everyday}] + rest
