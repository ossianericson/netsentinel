"""The Store upload may hand in an update, never publish one, and only with the owner's approval."""

import json
import re
from pathlib import Path

import pytest

import scripts.store_draft as store

ROOT = Path(__file__).resolve().parent.parent
_WORKFLOW = (ROOT / ".github" / "workflows" / "store-upload.yml").read_text(encoding="utf-8")
_CODE = "\n".join(ln for ln in _WORKFLOW.splitlines() if not ln.lstrip().startswith("#"))
_TEXTS = {"Description": "What it does", "ReleaseNotes": "What changed"}


def _draft(lower: bool = False) -> dict:
    """As `msstore submission get` prints it; the Store's own API spells the names in lower case."""
    draft = {
        "Id": "1", "Pricing": {"PriceId": "Free"}, "TargetPublishMode": "Immediate",
        "Listings": {"en-us": {"BaseListing": {
            "Description": "Login testing (password or key)", "ReleaseNotes": None, "Features": ["Map"]}}},
        "ApplicationPackages": [
            {"FileName": "NetSentinel-2.7.5.msix", "FileStatus": "PendingDelete"},
            {"FileName": "NetSentinel-2.9.1.msix", "FileStatus": "PendingUpload"}],
        "PackageDeliveryOptions": {"PackageRollout": {"IsPackageRollout": True, "PackageRolloutPercentage": 25.0}},
    }
    return json.loads(re.sub(r'"(\w)(\w*)":', lambda m: f'"{m[1].lower()}{m[2]}":', json.dumps(draft))) \
        if lower else draft


@pytest.mark.parametrize("lower", [False, True])
def test_the_draft_gets_the_texts_and_waits_for_the_owner(lower):
    draft, before = _draft(lower), _draft(lower)
    store.prepare(draft, "2.9.1", _TEXTS)
    spelled = (lambda name: name[0].lower() + name[1:]) if lower else (lambda name: name)
    listing = draft[spelled("Listings")]["en-us"][spelled("BaseListing")]
    assert listing == {spelled("Description"): "What it does", spelled("ReleaseNotes"): "What changed",
                       spelled("Features"): ["Map"]}
    assert draft[spelled("TargetPublishMode")] == "Manual"
    for name in ("Pricing", "ApplicationPackages", "PackageDeliveryOptions"):       # and nothing else
        assert draft[spelled(name)] == before[spelled(name)]


@pytest.mark.parametrize("version", ["2.9.2", "2.7.5"])
def test_a_draft_without_the_new_package_is_refused(version):
    with pytest.raises(SystemExit, match=f"NetSentinel-{version}.msix"):
        store.prepare(_draft(), version, _TEXTS)


def test_a_draft_without_an_english_listing_is_refused():
    draft = _draft()
    draft["Listings"]["sv-se"] = draft["Listings"].pop("en-us")
    with pytest.raises(SystemExit, match="sv-se"):
        store.prepare(draft, "2.9.1", _TEXTS)


def test_the_real_texts_fit_and_a_text_that_is_too_long_stops_it(tmp_path):
    document = store._listing.LISTING.read_text(encoding="utf-8")
    found = store.texts(document)
    assert "no password is asked for" in found["Description"] and len(found["ReleaseNotes"]) > 200
    with pytest.raises(SystemExit, match="1500"):
        store.texts(document.replace(found["ReleaseNotes"], "x" * 1501))
    with pytest.raises(SystemExit, match="Description"):
        store.texts("## What's new in this version\n")

    source, target = tmp_path / "draft.json", tmp_path / "changed.json"
    source.write_text(json.dumps(_draft()), encoding="utf-8")
    store.main([str(source), str(target), "2.9.1"])
    assert json.loads(target.read_text(encoding="utf-8"))["Listings"]["en-us"]["BaseListing"][
        "Description"] == found["Description"]


def test_the_key_is_used_only_after_the_owners_approval():
    triggers = _CODE.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    assert re.findall(r"^  (\w+):", triggers, re.MULTILINE) == ["workflow_dispatch", "push"]
    assert re.search(r"^    branches: \[store-upload\]", triggers, re.MULTILINE) and "tags" not in triggers
    assert re.findall(r"^permissions:\n((?:  .+\n)+)", _CODE, re.MULTILINE) == ["  contents: read\n"]
    jobs = re.split(r"^  (?=\w+:$)", _CODE.split("\njobs:\n", 1)[1], flags=re.MULTILINE)[1:]
    assert len(jobs) == 1 and all(re.search(r"^    environment: store\b", job, re.MULTILINE) for job in jobs)
    foreign = [use for use in re.findall(r"uses: (\S+)", _CODE) if not use.startswith("actions/")]
    assert foreign and all(re.search(r"@[0-9a-f]{40}$", use) for use in foreign), "it gets to see the key"


def test_nothing_is_handed_in_before_the_draft_is_set_to_wait():
    publish = _CODE.index("msstore publish ")
    assert "--noCommit" in _CODE[publish:].splitlines()[0]
    manual = _CODE.index("scripts/store_draft.py draft.json changed.json")
    update, hand_in = _CODE.index("msstore submission update"), _CODE.index("msstore submission publish")
    assert publish < manual < update < hand_in
    assert re.search(r"msstore submission update .* > /dev/null", _CODE), "it prints an upload address"
