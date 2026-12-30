# NetSentinel

**Find every device on your network, catch the faults that cause dropouts, and prove an outage to your ISP — all in one local app.**

Rogue bridge and broadcast storm detection, ARP spoof monitoring, port scanning and CVE lookup, and continuous stability logging. Free and open source — no account, no cloud, no telemetry.

---

## Install

**Windows** — [get it from the Microsoft Store](https://apps.microsoft.com/detail/9NZ124C7HJWS), or:

```powershell
winget install NetSentinel.NetSentinel
```

Or download `NetSentinel-Setup-*.exe` from the [latest release](https://github.com/ossianericson/netsentinel/releases/latest) and run as Administrator.

**macOS**

Download `NetSentinel-macOS.zip`, unzip, right-click → Open (first launch bypasses Gatekeeper). Requires `brew install libpcap` for Layer 2 features.

**Linux**

Ubuntu 22.04, Debian 12 and newer: download `netsentinel_…_amd64.deb` and open it, or run `sudo apt install ./netsentinel_*_amd64.deb`. NetSentinel is in the menu then.

Every other Linux: download `NetSentinel-…-x86_64.AppImage`, allow it to run as a program, and start it (it needs `fuse3`, which most desktops have). Neither needs `sudo` to run.

---

## What it answers

| Your question | Where NetSentinel answers it |
|---|---|
| "What is that unknown device on my Wi-Fi?" | **Devices** — ARP scan with name, maker, kind of device and risk level |
| "Why does my internet drop every 30 seconds?" | **Rogue Bridge (STP)** — names the devices that act as root bridge, from BPDU capture |
| "Is it my ISP or my router?" | **Root Cause Correlator** — hop-by-hop ping chain, plain-English verdict |
| "Something is slow and I don't know what" | **What's Wrong?** — sequences DNS, storm, STP, and ISP checks |
| "Is someone spoofing my gateway?" | **ARP Spoof Watch** — detects IP–MAC mapping conflicts |
| "Which app is eating my bandwidth?" | **App Traffic** (needs Npcap) and **Active Connections** — traffic per device and type, and which program on this PC talks to what |
| "How do I prove this outage to support?" | **Network Logger**, then **Network Grade** → ISP Accountability Report (one HTML file) |
| "Is anything of mine exposed?" | **Security Overview** — port scan, CVE lookup and TLS checks with one letter grade; **Exposed to Internet** reads the ports your router forwards |
| "Are any of my certificates about to expire?" | **TLS & Exposure** — hourly checks, 30-day pre-expiry alerts |
| "Why won't this one service load?" | **Service Diagnostics** — DNS/TCP/HTTPS/traceroute per service, failure-layer classification |

---

## Quick start

1. **Start the app and click Scan** in the top bar — devices appear first, the full scan takes about a minute. No admin rights needed
2. **Open What's Wrong?** when something is slow or keeps dropping: pick the symptom, and it chooses the tests
3. **Right-click a device** for Port Scan, How to Fix and Wake-on-LAN
4. **Let the Network Logger run for 30 minutes or more**, then open Network Grade and generate the ISP report
5. **Run as Administrator** (and install Npcap on Windows) only for the pages marked **admin** or **Npcap**: port scans, OS detection and packet capture

---

## Documentation

- [Feature Reference](feature-reference.md) — every page and feature, by menu section
- [Architecture](architecture.md) — codebase structure, key design decisions, adding a new feature
- [Hardware Integrations](hardware-plugins.md) — bundled plugins, writing your own, `.nspkg` format
- [Scan Plugin Authoring](plugin-authoring.md) — custom security checks against the device list
- [Contributing](contributing.md) — dev setup, PR checklist, three contribution tracks
- [Chaos / Monkey Testing](chaos-testing.md) — `.\test.ps1` UI chaos runner, memory soak mode, and the `AI_REPORT.md` triage file
- [Networking Guide](networking-guide.md) — plain-English explanations of ARP, STP, DNS, TCP, DHCP
- [Incident Patterns](incident-patterns.md) — real-world faults behind the speed-drop and filtered-layer detectors; on-demand vs. tray coverage

---

## Privacy

No telemetry. No cloud. No accounts. All scanning and analysis runs on your PC.

Some connections happen on their own (an update check, a speed-test server list, internet checks and monitoring pings, vendor lookups for unrecognised devices); others only when you run a feature. The privacy policy lists every one, with what it sends and why.

Full details: [Privacy policy](privacy-policy.md) · [Security policy](https://github.com/ossianericson/netsentinel/blob/main/SECURITY.md)
