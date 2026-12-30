"""
scripts/extract_changelog.py — Build a GitHub Release body from README.md changelog.

Extracts the ### vX.Y.Z block for the given version and writes release_body.md
containing the changelog entry followed by the static install instructions.

Usage (called from release.yml):
    python scripts/extract_changelog.py <version>

Writes:
    release_body.md  (passed to softprops/action-gh-release as body_path)
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

_STATIC_TAIL = """\
### Recommended install

```powershell
winget install NetSentinel.NetSentinel
```

Or download manually:

| Platform | File | Notes |
|---|---|---|
| **Windows** | `NetSentinel-Setup-*.exe` | Installer — adds to Start Menu + PATH. Use winget (above) instead if possible. |
| **Windows** | `NetSentinel-svc.exe` | Background Windows service (not in winget). |
| **macOS** | `NetSentinel-macOS.zip` | GUI — unzip, right-click → Open. |
| **macOS** | `NetSentinel-cli-macOS` | Headless CLI. |
| **Linux** | `netsentinel_*_amd64.deb` | GUI for Ubuntu 22.04, Debian 12 and newer: open it, or `sudo apt install ./netsentinel_*_amd64.deb` |
| **Linux** | `NetSentinel-*-x86_64.AppImage` | GUI for every other Linux: one file. Allow it to run as a program, then start it. No `sudo` |
| **Linux** | `NetSentinel-cli-linux` | Headless CLI. |

### What it does
- Finds every device on your network and says what it is
- Tells you where a fault is: your PC, Wi-Fi, router, ISP or the service itself
- Logs dropouts and exports an ISP report with a timestamped outage log
- Checks security: open ports, known CVEs, certificates, rogue DHCP servers and ARP spoofing
- Runs on your PC: no account, no telemetry, no cloud

Everything it can do: [README](https://github.com/ossianericson/netsentinel#readme) · What it connects to: [privacy policy](https://github.com/ossianericson/netsentinel/blob/main/PRIVACY.md)
"""


def extract_changelog(readme: str, version: str) -> str:
    """Return the ### vVERSION block from readme, or a fallback string."""
    # README shows one version only, so the block ends at the rule or heading after it,
    # not at the next version: without that the notes ran on into "About" and "License".
    pattern = rf"(### v{re.escape(version)}\b.*?)(?=\n### v|\n---\s*\n|\n## |\Z)"
    m = re.search(pattern, readme, re.DOTALL)
    if m:
        return m.group(1).strip()
    return f"### v{version}\n\n_No changelog entry found._"


def main() -> None:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <version>", file=sys.stderr)
        sys.exit(1)

    version = sys.argv[1]
    readme = Path("README.md").read_text(encoding="utf-8")
    changelog = extract_changelog(readme, version)

    body = (
        f"## NetSentinel v{version}\n\n"
        f"{changelog}\n\n"
        f"---\n\n"
        f"{_STATIC_TAIL}"
    )

    Path("release_body.md").write_text(body, encoding="utf-8")
    print(f"release_body.md written ({len(body)} chars)", flush=True)
    print(f"Changelog entry preview:\n{changelog[:300]}", flush=True)


if __name__ == "__main__":
    main()
