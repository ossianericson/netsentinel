"""
Retired claims must not come back to the public documents or the in-app help
(doc audit 2026-12-13).

Each pattern below is a claim that was found to be false and corrected. The test scans
the documents people outside the project read: the README, SECURITY, CONTRIBUTING,
PRIVACY, the docs site and the Store listing. When an audit corrects another claim, add
its pattern here with the fact it contradicts, so it cannot drift back.

Internal plans (``docs/internal``, ``docs/spikes``) are excluded: they quote the old
wording on purpose.
"""
from __future__ import annotations

import html
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# (pattern, regex flags, the fact it contradicts)
_RETIRED: list[tuple[str, int, str]] = [
    (r"100\s*%\s*local", re.I,
     "The app connects to the internet (update check, speed tests, vendor lookups). "
     "Say 'no account, no telemetry, no cloud' instead."),
    (r"nothing leaves your machine", re.I,
     "Some data does leave the machine (see PRIVACY.md). Link the privacy policy instead."),
    (r"every outbound connection|started by you and documented", re.I,
     "The update check, speed-test server list and monitoring pings start on their own."),
    (r"exhaustive list|never makes automatic", re.I,
     "There are automatic connections; PRIVACY.md is the full list."),
    (r"SMB, FTP|SSH/SMB|SSH and SMB|(credential|login)[^\n]{0,80}\bTelnet\b", re.I,
     "Login Test checks SSH only, with a key."),
    (r"\(password or key\)", re.I,
     "Login Test asks for no password (decided 2026-12-22)."),
    (r"Stability Log(ger)?\b|DNS & Connectivity|DNS & Outages|Devices on Network|Root Cause Analysis"
     r"|Help & Shortcuts", 0,
     "Old page names: the pages are 'Network Logger', 'DNS & Stability', 'Devices', "
     "'Root Cause Correlator' and 'Help & Reference'."),
    (r"sandbox(ed)? (execution|subprocess)|(run|runs|executed) in a sandbox", re.I,
     "Plugins (scan and hardware) run inside the NetSentinel process; they are not sandboxed."),
    (r"public vantage point|probing common ports from", re.I,
     "Exposed to Internet reads the router's UPnP table; nothing is probed from outside."),
    (r"has communicated with an IP flagged|addresses your devices talk to"
     r"|Cross-references device IP addresses", re.I,
     "Threat Intel checks the IPs you choose; it does not watch your devices' traffic."),
    (r"on any LAN device", re.I,
     "The web dashboard (/dashboard) answers on this PC only."),
    (r"ML-based", 0,
     "Trend Forecasts fits straight-line trends; there is no machine learning."),
    (r"Powered by the Network Logger CSV|Network Logger ping history", 0,
     "Availability History and Uptime come from the availability monitor, not the Logger CSV."),
    (r"signed and hash-verified|tampered bundled", re.I,
     "The installed app has no list of plugin fingerprints: users may edit their copy."),
    (r"MikroTik[^\n]{0,40}REST API|OpenWrt[^\n]{0,20}ubus|Synology NAS \(DSM", 0,
     "The integrations use MikroTik's binary API (port 8728), OpenWrt's LuCI JSON-RPC and Synology routers (SRM)."),
]

# In-app help text, read by every user: scanned line by line like the documents.
_IN_APP_HELP = ["ui/help.py", "ui/help_tab.py", "ui/pages/discover_data.py",
                "ui/pages/threat_intel_page.py"]


def _public_documents() -> list[Path]:
    docs = [ROOT / "README.md", ROOT / "SECURITY.md", ROOT / "CONTRIBUTING.md",
            ROOT / "PRIVACY.md", ROOT / "assets" / "store" / "partner-center-listing.md",
            ROOT / ".github" / "winget" / "NetSentinel.NetSentinel.locale.en-US.yaml"]
    for p in sorted((ROOT / "docs").rglob("*.md")):
        rel = p.relative_to(ROOT / "docs").parts
        if rel[0] not in ("internal", "spikes"):
            docs.append(p)
    docs.extend(ROOT / rel for rel in _IN_APP_HELP)
    return docs


def test_document_list_is_not_empty():
    names = {p.name for p in _public_documents()}
    assert {"README.md", "partner-center-listing.md", "index.md", "help_tab.py"} <= names


def test_no_retired_claim_is_back():
    hits = []
    for path in _public_documents():
        text = html.unescape(path.read_text(encoding="utf-8"))      # "DNS &amp; Outages" stayed for months
        for n, line in enumerate(text.splitlines(), 1):
            for pattern, flags, why in _RETIRED:
                if re.search(pattern, line, flags):
                    hits.append(f"{path.relative_to(ROOT).as_posix()}:{n}: {why}")
    assert not hits, "Retired claims found:\n  " + "\n  ".join(hits)
