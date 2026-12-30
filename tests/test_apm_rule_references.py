"""
test_apm_rule_references.py

Every repo path a rule or skill cites in backticks must exist. Rules that point
at a moved or deleted file rot silently: the 2026-12-05 doc audit found
`.claude/skills/commit-gate.md` (skills moved to `<name>/SKILL.md`) and
`app.py::_apply_console_decoding()` (moved to `modules/console_codec.py`) still
cited as live, with nothing to flag either.

Scope is deliberately narrow — backticked paths under a top-level repo directory
only. Symbol names are not checked (Win32 APIs, YAML keys and stdlib internals
make that too noisy to gate on); paths have no false positives worth the name.

Enforcement for RULE-APM1 (keep APM rules current). Fix a failure by correcting
the path in `.apm/`, then: apm install --target claude && apm compile --target claude --clean.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
SOURCES = sorted(
    list((ROOT / ".apm" / "instructions").glob("*.instructions.md"))
    + list((ROOT / ".apm" / "skills").glob("*/SKILL.md"))
)

_TOP_DIRS = ("modules", "nethelper", "ui", "workers", "tests", "tools", "docs", "plugins", ".apm", ".claude", ".github")
_CITED = re.compile(r"`((?:" + "|".join(re.escape(d) for d in _TOP_DIRS) + r")/[^`\s]+)`")

# Cited on purpose though absent. Each entry needs its reason.
_ALLOWED_ABSENT = {
    # v1.9.43 changelog entry quoted as a format example; both files were later removed.
    "modules/isp_telemetry.py",
    "ui/pages/classroom_page.py",
    # QSettings key, not a path.
    "ui/onboarding_v2_done",
    # Fossils cited precisely because they must NOT exist (RULE-APM1, /doc-audit Step 3).
    ".github/instructions",
    "tests/CLAUDE.md",
    "tests/AGENTS.md",
}


def _normalise(raw: str) -> str | None:
    """Reduce a backticked citation to the repo path it names, or None to skip it."""
    path = raw.split("::")[0].split("#")[0].rstrip(".,:;)/")
    if any(c in path for c in "*<>{}$%") or re.search(r"\bfoo\b|x_helpers|big_module", path):
        return None  # glob, template or placeholder
    return path


def _resolves(path: str) -> bool:
    if (ROOT / path).exists():
        return True
    # `modules/utils_net.RTT_UNIT` — a dotted symbol on a module path
    stem = path.rsplit(".", 1)[0]
    return stem != path and (ROOT / f"{stem}.py").exists()


def dead_citations(text: str) -> list[tuple[int, str]]:
    """(line number, path) for every cited repo path that does not exist."""
    dead = []
    for ln, line in enumerate(text.splitlines(), 1):
        for m in _CITED.finditer(line):
            path = _normalise(m.group(1))
            if path and path not in _ALLOWED_ABSENT and not _resolves(path):
                dead.append((ln, path))
    return dead


def test_detector_flags_a_dead_path():
    """Guard the detector itself: the exact citation the 2026-12-05 audit found."""
    text = "see the Step 2 command in `.claude/skills/commit-gate.md`.\n`modules/utils_net.RTT_UNIT`"
    assert dead_citations(text) == [(1, ".claude/skills/commit-gate.md")]


def test_sources_found():
    assert SOURCES, "no .apm instructions or skills found — path layout changed?"


@pytest.mark.parametrize("src", SOURCES, ids=lambda p: str(p.relative_to(ROOT)).replace("\\", "/"))
def test_cited_paths_exist(src: Path):
    dead = dead_citations(src.read_text(encoding="utf-8"))
    assert not dead, (
        f"{src.relative_to(ROOT)} cites repo paths that do not exist:\n  "
        + "\n  ".join(f"line {ln}: {p}" for ln, p in dead)
        + "\nFix the path in .apm/ (or add it to _ALLOWED_ABSENT with a reason), then: "
        "apm install --target claude && apm compile --target claude --clean"
    )
