"""The text of a GitHub release comes from README.md (scripts/extract_changelog.py).

README holds one version block. The old pattern looked for the next version to end it, so
every release page also carried README's "About", donation links and "License" (session 22).
"""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "extract_changelog", ROOT / "scripts" / "extract_changelog.py")
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
extract_changelog = _mod.extract_changelog


def test_block_ends_at_the_rule_after_it():
    readme = "## Changelog\n\n### v9.9.9 (current)\n\n- One\n- Two\n\n---\n\n## About\n\nText\n"
    assert extract_changelog(readme, "9.9.9") == "### v9.9.9 (current)\n\n- One\n- Two"


def test_block_ends_at_a_heading_or_the_next_version():
    assert extract_changelog("### v2.0.0\n- A\n\n## About\nx", "2.0.0") == "### v2.0.0\n- A"
    assert extract_changelog("### v2.0.0\n- A\n\n### v1.0.0\n- B", "2.0.0") == "### v2.0.0\n- A"


def test_missing_version_says_so():
    assert "No changelog entry found" in extract_changelog("### v1.0.0\n- A", "2.0.0")


def test_real_readme_gives_the_release_notes_only():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    version = re.search(r"### v(\d+\.\d+\.\d+)", readme).group(1)
    block = extract_changelog(readme, version)
    assert "- " in block
    assert "## About" not in block and "License" not in block
    # Links in a release page are not relative to the repository.
    assert not re.search(r"\]\((?!https?://)", block)
