"""store_draft.py: fills the draft of a Microsoft Store update.

.github/workflows/store-upload.yml runs it between `msstore submission get` and `msstore submission
update`. It puts "Description" and "What's new in this version" from
assets/store/partner-center-listing.md into the English listing, and sets the publish mode to Manual:
after certification the update waits until the owner presses "Publish now" in Partner Center.

    python scripts/store_draft.py draft.json changed.json 2.9.1

It stops, and changes nothing, when the draft does not hold the new package or a text is too long.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "check_listing_lengths", ROOT / "assets" / "store" / "check_listing_lengths.py")
_listing = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_listing)

#: Field of the Store API -> heading in the listing document
TEXTS = {"Description": "Description", "ReleaseNotes": "What's new in this version"}


def _key(node: dict, name: str) -> str:
    """The name as this JSON spells it: the API writes "description", Microsoft's tool "Description"."""
    for key in node:
        if key.lower() == name.lower():
            return key
    lower = bool(node) and next(iter(node))[:1].islower()
    return name[:1].lower() + name[1:] if lower else name


def texts(document: str) -> dict[str, str]:
    """Both texts from the listing document, within the Store's limits."""
    found = {}
    for field, heading in TEXTS.items():
        body, limit = _listing._block_after(document, heading), _listing.SINGLE_FIELDS[heading]
        if not body:
            raise SystemExit(f"'{heading}' is missing in the listing document")
        if len(body) > limit:
            raise SystemExit(f"'{heading}' has {len(body)} characters, the Store allows {limit}")
        found[field] = body
    return found


def prepare(draft: dict, version: str, new_texts: dict[str, str]) -> list[str]:
    """Change *draft* in place and return what was done, one line each."""
    package = f"NetSentinel-{version}.msix"
    packages = draft.get(_key(draft, "ApplicationPackages")) or []
    waiting = [p.get(_key(p, "FileName")) for p in packages
               if p.get(_key(p, "FileStatus")) == "PendingUpload"]
    if waiting != [package]:
        raise SystemExit(f"the draft should hold {package} as its only new package, not {waiting}")

    listings = draft.get(_key(draft, "Listings")) or {}
    english = [name for name in listings if name.lower() in ("en-us", "en")]
    if len(english) != 1:
        raise SystemExit(f"no single English listing in the draft, only {sorted(listings)}")
    listing = listings[english[0]]
    base = listing[_key(listing, "BaseListing")]

    done = [f"package: {package}"]
    for field, text in new_texts.items():
        key = _key(base, field)
        done.append(f"{field}: {'unchanged' if base.get(key) == text else 'new text'}, {len(text)} characters")
        base[key] = text
    draft[_key(draft, "TargetPublishMode")] = "Manual"
    done.append("goes live only when the owner presses 'Publish now' in Partner Center")
    return done


def main(argv: list[str]) -> None:
    source, target, version = argv
    draft = json.loads(Path(source).read_text(encoding="utf-8-sig"))
    document = _listing.LISTING.read_text(encoding="utf-8")
    for line in prepare(draft, version, texts(document)):
        print(line)
    Path(target).write_text(json.dumps(draft), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1:])
