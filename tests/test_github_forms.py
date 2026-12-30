"""GitHub issue forms (session 22).

GitHub shows a form with a mistake in it to nobody and says so nowhere: the old bug report
began with a byte order mark, which can hide the header from the parser.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parent.parent
_DIR = ROOT / ".github" / "ISSUE_TEMPLATE"
_FORMS = sorted(p for p in _DIR.glob("*.yml") if p.name != "config.yml")
_INPUTS = {"input", "textarea", "dropdown", "checkboxes"}


def _load(path: Path) -> dict:
    raw = path.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), f"{path.name} starts with a byte order mark"
    return yaml.safe_load(raw.decode("utf-8"))


def test_forms_exist():
    assert len(_FORMS) >= 4


@pytest.mark.parametrize("path", _FORMS, ids=lambda p: p.name)
def test_form_has_what_github_requires(path):
    form = _load(path)
    assert form["name"] and form["description"]
    ids = [b["id"] for b in form["body"] if b["type"] != "markdown"]
    assert ids and len(ids) == len(set(ids))
    for block in form["body"]:
        attrs = block["attributes"]
        if block["type"] == "markdown":
            assert attrs["value"].strip()
            continue
        assert block["type"] in _INPUTS
        assert re.fullmatch(r"[A-Za-z0-9_-]+", block["id"])
        assert attrs["label"]
        if block["type"] == "dropdown":
            assert len(attrs["options"]) == len(set(attrs["options"])) > 1
        if block["type"] == "checkboxes":
            assert all(o["label"] for o in attrs["options"])


@pytest.mark.parametrize("name", ["1_wrong_result.yml", "2_bug_report.yml"])
def test_report_forms_warn_that_the_page_is_public(name):
    text = (_DIR / name).read_text(encoding="utf-8")
    assert "This page is public" in text and "MAC addresses" in text


@pytest.mark.parametrize("name", ["1_wrong_result.yml", "2_bug_report.yml"])
def test_a_report_from_linux_can_say_which_package(name):
    """The .deb and the AppImage fail in different ways. And nothing on Linux needs libpcap since v2.9.5."""
    blocks = {block.get("id"): block["attributes"] for block in _load(_DIR / name)["body"]}
    offered = " ".join(blocks["install"]["options"])
    assert ".deb" in offered and "AppImage" in offered
    assert not any("libpcap" in option["label"] for option in blocks["rights"]["options"])


def test_security_reports_are_sent_to_the_private_form():
    links = _load(_DIR / "config.yml")["contact_links"]
    assert any(link["url"].endswith("/security/advisories/new") for link in links)
    assert all(link["name"] and link["about"] for link in links)
