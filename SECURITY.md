# Security Policy

## Supported Versions

NetSentinel follows a **rolling-release model** — only the latest release receives security patches.
Older releases are not backported.

| Version | Supported |
|---|---|
| Latest release | ✅ Yes |
| Any older release | ❌ No — please upgrade |

---

## Reporting a Vulnerability

**Do not open a public GitHub issue for security vulnerabilities.**

### Preferred: GitHub Private Vulnerability Reporting

Open a private advisory directly in this repository:
👉 **[Report a vulnerability](https://github.com/ossianericson/netsentinel/security/advisories/new)**

GitHub encrypts the report end-to-end and notifies the maintainer without public disclosure.

### Fallback: GitHub profile

If you cannot use GitHub's advisory system, open a message via the [GitHub profile](https://github.com/ossianericson) or use the advisory link above and describe:

- A description of the vulnerability
- Steps to reproduce
- The potential impact (what an attacker could achieve)
- Your severity assessment (CVSS score if you have one)

Encrypt sensitive details with the [PGP key on Keybase](https://keybase.io/ossianericson) if needed.

### Response SLAs

| Milestone | Target |
|---|---|
| Acknowledgement | 24 hours |
| Severity assessment | 72 hours |
| Critical (CVSS ≥ 9.0) patch | 7 days |
| High (CVSS 7.0–8.9) patch | 14 days |
| Medium (CVSS 4.0–6.9) patch | 30 days |
| Low (CVSS < 4.0) | Next scheduled release |

Reporters are credited in release notes unless they request anonymity.

---

## CVSS Severity Classification

| Severity | CVSS Score | Example |
|---|---|---|
| Critical | 9.0–10.0 | Remote code execution, privilege escalation to SYSTEM |
| High | 7.0–8.9 | Local privilege escalation, credential theft |
| Medium | 4.0–6.9 | Information disclosure, UI spoofing with user interaction |
| Low | 0.1–3.9 | Crash requiring local access, minor info leak |
| Informational | 0.0 | Hardening recommendation, best-practice deviation |

---

## Threat Model

NetSentinel is a **local desktop application** with no cloud backend. Understanding what data it
touches is essential for assessing its attack surface.

### Data handling

| Data type | Where it lives | Sent externally? |
|---|---|---|
| Raw network packets (Npcap/libpcap) | **RAM only** — never written to disk | Never |
| Device inventory (MAC, IP, hostname, vendor) | Local SQLite DB in the app data folder | A device's MAC goes to `api.macvendors.com` when the offline vendor database does not know it (can be turned off). Otherwise only to services you set up: notifications, MQTT, the REST API's external access |
| Speed test results, RTT/latency samples, modem and mesh signal data | Local SQLite DB | Never |
| Threat intelligence blocklists | Local cache files, downloaded from Feodo Tracker, Emerging Threats and NetAPI when you click Update Feeds | Never |
| GeoLite2 city DB | Local file, downloaded when you ask | Never |
| AbuseIPDB lookups | Your own API key, in the OS keychain | One public IP per check, only when you ask |

### Network connections

Some connections happen on their own: an update check and a speed-test server list at startup,
internet checks and monitoring pings while the app runs, and vendor lookups for devices the
offline database does not know. Others happen only when you run a feature or turn one on.
[PRIVACY.md](PRIVACY.md#connections-netsentinel-makes) is the complete list, with what each
connection sends and why. A test (`tests/test_privacy_policy.py`) fails when the code names an
internet host that list does not.

### Out-of-scope threats

- Attacks requiring physical access to the machine
- Denial-of-service against the local UI process
- Vulnerabilities in third-party dependencies — report these upstream
- Issues requiring the attacker to already have Administrator / SYSTEM privileges

### In-scope threats

- Code injection via parsed data (PCAP files, imported JSON/CSV, blocklist files)
- Privilege escalation beyond what the user explicitly authorised during a scan
- Data exfiltration through a compromised module or malicious blocklist feed
- Man-in-the-middle attacks on GeoLite / blocklist downloads (mitigated: HTTPS + SHA256 pinning planned)
- Symlink / path traversal attacks on local DB or config files

---

## Verifying a Release

Every release is signed and includes a SHA256 checksum file. You can verify any download before
running it.

### 1 — SHA256 checksum

Download `SHA256SUMS.txt` from the [release page](https://github.com/ossianericson/netsentinel/releases/latest).

**Windows (PowerShell)**
```powershell
$expected = (Get-Content SHA256SUMS.txt | Select-String "NetSentinel-Setup").ToString().Split(" ")[0]
$actual   = (Get-FileHash "NetSentinel-Setup-*.exe" -Algorithm SHA256).Hash.ToLower()
if ($expected -eq $actual) { "✅ Checksum OK" } else { "❌ MISMATCH — do not run" }
```

**macOS / Linux**
```bash
sha256sum --check --ignore-missing SHA256SUMS.txt     # on a Mac: shasum -a 256 --check --ignore-missing SHA256SUMS.txt
```

### 2 — Cosign signature (keyless / Sigstore)

The Windows installer is signed with [cosign](https://github.com/sigstore/cosign) using GitHub
Actions OIDC — no long-lived private key exists. The signature is rooted in Sigstore's public
transparency log.

```bash
# Install cosign: https://docs.sigstore.dev/cosign/system_config/installation/
cosign verify-blob \
  --bundle NetSentinel-Setup-*.exe.bundle \
  --certificate-identity-regexp "https://github.com/ossianericson/netsentinel/.*" \
  --certificate-oidc-issuer "https://token.actions.githubusercontent.com" \
  "NetSentinel-Setup-*.exe"
```

A passing `cosign verify-blob` proves the file was produced by this repository's GitHub Actions
workflow and has not been tampered with since signing.

### 3 — VirusTotal scan

Each release description includes a direct link to the VirusTotal analysis of the installer
run during the CI build. Look for **"VirusTotal: 0/72"** in the release notes.

---

## Scope

### In scope

- NetSentinel GUI (`app.py`, `ui/`, `modules/`, `workers/`)
- The packet code (`nethelper/`), on Linux also as a helper that keeps one right of root ([design and limits](docs/spikes/linux-network-helper.md))
- NetSentinel CLI (`cli.py`)
- NetSentinel Windows Service (`service.py`)
- Installer (`installer.iss`), MSIX package, `.deb` and AppImage (`packaging/`)
- GitHub Actions release workflow (supply-chain security)

### Out of scope

- Third-party libraries (report to their maintainers)
- The operating system, Npcap driver, or Qt framework
- Attacks requiring physical access or pre-existing SYSTEM privileges
- Self-XSS or UI redressing that requires the attacker to already control the machine
