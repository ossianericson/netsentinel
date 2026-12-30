"""
Privacy policy drift guards (doc audit 2026-12-13).

PRIVACY.md is the one place that lists every internet connection NetSentinel makes.
These tests stop it drifting from the code:

* every internet host written in the app's source is named in PRIVACY.md, or is in
  ``_NOT_CONTACTED`` / ``_CATALOGUE_FILES`` with the reason it needs no row;
* ``docs/privacy-policy.md`` (the docs-site copy) is identical to PRIVACY.md.

Adding a connection to a new host fails the first test until PRIVACY.md says what is
sent there, when, and why.
"""
from __future__ import annotations

import ipaddress
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRIVACY = ROOT / "PRIVACY.md"
DOCS_COPY = ROOT / "docs" / "privacy-policy.md"

# Hosts written in the source that the app never connects to on its own behalf.
# Each needs a reason; "opened in the browser" means a link the user clicks.
_NOT_CONTACTED: dict[str, str] = {
    "adaptivecards.io": "names the format of a Microsoft Teams message; never opened",
    "github.com": "release, repository and issue links, opened in the browser",
    "ossianericson.github.io": "documentation site link, opened in the browser",
    "nvd.nist.gov": "CVE detail links, opened in the browser (lookups use services.nvd.nist.gov)",
    "www.abuseipdb.com": "API key sign-up link, opened in the browser",
    "pushover.net": "docstring link; deliveries go to api.pushover.net",
    "npcap.com": "Npcap download link, opened in the browser",
    "eff.org": "link in help text, opened in the browser",
    "donate.wikimedia.org": "link in help text, opened in the browser",
    "www.linkedin.com": "author link, opened in the browser",
    "www.w3.org": "XML/SVG namespace identifier, never fetched",
    "schemas.xmlsoap.org": "SOAP namespace identifier (UPnP), never fetched",
    "cdnjs.cloudflare.com": "dev-only fallback; the bundled cytoscape.js is used",
}

# Files whose hosts are a user-chosen catalogue, covered by one PRIVACY.md row
# ("Service Diagnostics: the services you test").
_CATALOGUE_FILES = {"modules/service_diagnostics.py"}

_HOST_RE = re.compile(r"https?://([A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9-]+)+)")


def _source_files() -> list[Path]:
    files = [ROOT / "app.py", ROOT / "cli.py", ROOT / "svc.py"]
    for pkg in ("modules", "nethelper", "workers", "ui"):
        files.extend(sorted((ROOT / pkg).rglob("*.py")))
    return files


def _is_internet_hostname(host: str) -> bool:
    """Skip IP literals and placeholders such as 192.168.x.1 — addresses on the
    user's own network, or public IPs already named in PRIVACY.md by address."""
    if host[0].isdigit():
        return False
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        return True


def _hosts_in_source() -> dict[str, set[str]]:
    """host -> the files (repo-relative) that mention it."""
    found: dict[str, set[str]] = {}
    for path in _source_files():
        rel = path.relative_to(ROOT).as_posix()
        for host in _HOST_RE.findall(path.read_text(encoding="utf-8")):
            host = host.lower()
            if _is_internet_hostname(host):
                found.setdefault(host, set()).add(rel)
    return found


def _named_in(text: str, host: str) -> bool:
    # Whole-host match: "nvd.nist.gov" must not pass because "services.nvd.nist.gov" is listed.
    return re.search(r"(?<![A-Za-z0-9.-])" + re.escape(host) + r"(?![A-Za-z0-9-])", text) is not None


def test_scanner_finds_the_hosts_it_is_meant_to_find():
    """Self-test: if the scan silently found nothing, every other check would pass."""
    hosts = set(_hosts_in_source())
    assert {"api.github.com", "api.macvendors.com"} <= hosts
    assert not any(h[0].isdigit() for h in hosts)


def test_every_internet_host_in_the_code_is_in_the_privacy_policy():
    text = PRIVACY.read_text(encoding="utf-8")
    missing = []
    for host, files in sorted(_hosts_in_source().items()):
        if host in _NOT_CONTACTED or files <= _CATALOGUE_FILES:
            continue
        if not _named_in(text, host):
            missing.append(f"{host}  ({', '.join(sorted(files))})")
    assert not missing, (
        "These hosts appear in the code but not in PRIVACY.md. Add a row saying when the "
        "app connects, what it sends and why (and how to turn it off), or, if the app "
        "never connects to it, add it to _NOT_CONTACTED with the reason:\n  "
        + "\n  ".join(missing)
    )


def test_allowlist_has_no_stale_entries():
    """An allowlisted host that is no longer in the code should go."""
    hosts = _hosts_in_source()
    stale = [h for h in _NOT_CONTACTED if h not in hosts]
    assert not stale, f"Remove these from _NOT_CONTACTED: {stale}"


def test_docs_site_copy_is_identical_to_privacy_md():
    a = PRIVACY.read_text(encoding="utf-8")
    b = DOCS_COPY.read_text(encoding="utf-8")
    assert a == b, (
        "docs/privacy-policy.md must be an exact copy of PRIVACY.md "
        "(copy PRIVACY.md over it; PRIVACY.md is the source)."
    )
