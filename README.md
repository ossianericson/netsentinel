# NetSentinel

**Find every device on your network, catch the faults that cause dropouts, and prove an outage to your ISP — all in one local app.**

Free and open source, for Windows, macOS and Linux. No account, no telemetry, no cloud. It explains what it finds in plain English, and shows the raw data to anyone who wants it.

[![Version](https://img.shields.io/github/v/release/ossianericson/netsentinel?include_prereleases&style=flat-square)](https://github.com/ossianericson/netsentinel/releases/latest)
[![License](https://img.shields.io/github/license/ossianericson/netsentinel?style=flat-square)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey?style=flat-square)](#install)
[![Tests](https://img.shields.io/badge/tests-12763-brightgreen?style=flat-square)](#quality)
[![CI](https://github.com/ossianericson/netsentinel/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ossianericson/netsentinel/actions/workflows/ci.yml)
[![CodeQL](https://github.com/ossianericson/netsentinel/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/ossianericson/netsentinel/actions/workflows/codeql.yml)

**Get it:** [Microsoft Store](https://apps.microsoft.com/detail/9NZ124C7HJWS) &nbsp;·&nbsp; `winget install NetSentinel.NetSentinel` &nbsp;·&nbsp; [macOS, Linux and installer downloads](https://github.com/ossianericson/netsentinel/releases/latest) &nbsp;·&nbsp; [Is it safe to run?](#is-it-safe-to-run)

<p align="center">
  <img src="assets/screenshots/hero.gif" alt="What's Wrong? in NetSentinel: pick the symptom My internet is slow, watch every link being tested for one minute (sped up here), and read the verdict: the internet link keeps dropping, modem or ISP" width="860"/>
</p>

**75 tools in one app** — discovery, monitoring, diagnostics, security audit, automation and learning. New to networking? Start with **What's Wrong?** and let it choose the tests.

**12,763 tests &nbsp;·&nbsp; 14-hour chaos run without a crash &nbsp;·&nbsp; MIT License**

---

## At a glance

| | |
|---|---|
| **Discover** | Device inventory with vendor/model ID, topology map, Wi-Fi scan, DHCP/DNS-zone mapping |
| **Monitor** | Live bandwidth, availability history, background stability logger, syslog + SNMP traps |
| **Diagnose** | One-click "What's Wrong?" triage, Root Cause Correlator, Service Diagnostics |
| **Report** | Network grade A–F, ISP Accountability Report, one-click network documentation export |
| **Audit** | Port scan, CVE lookup, TLS monitor, SSH login test, OS detection *(some need admin or Npcap)* |
| **Automate** | Read-only REST API, MQTT / Home Assistant, shell hooks, scheduled scans |
| **Learn** | Interactive protocol visualizer + guided Lab Mode, mapped to CompTIA Network+ / CCNA |

---

## What it answers

| Your question | Where NetSentinel answers it |
|---|---|
| "What is that unknown device on my Wi-Fi?" | **Devices** — full inventory with IP, MAC, hostname, vendor, model and risk level for everything on the LAN |
| "Why does my internet drop every 30–45 seconds?" | **Rogue Bridge (STP)** — captures BPDUs and names the device that stole the root bridge role, a classic cause of repeating short outages |
| "Is it my ISP or my router?" | **Root Cause Correlator** — a hop-by-hop ping chain isolates where the loss actually starts, then states a plain-English verdict |
| "How do I prove this outage to support?" | **ISP Accountability Report** — the route to the internet, DNS latency and a timestamped outage log as one HTML file; run **Hop-by-Hop Trace** first and it includes packet loss per hop |
| "Something is slow and I don't know what" | **What's Wrong?** — one click sequences DNS, storm, STP and ISP checks, then ranks the findings by likely cause |
| "Is anything of mine exposed?" | **Security Overview** — port scan, OS fingerprint, CVE lookup, TLS expiry and an SSH login test, with a letter grade summarising your posture |
| "Which app is eating my bandwidth?" | **App Traffic** and **Active Connections** — per-application breakdown plus a process-to-socket map with one-click firewall block |
| "Is someone spoofing my gateway?" | **ARP Spoof Watch** — real-time detection of the IP–MAC conflicts that indicate an active man-in-the-middle |
| "Why won't this one service load?" | **Service Diagnostics** — DNS/TCP/HTTPS/traceroute probes against any host, classifying which layer failed (including "filtered" — blocked despite a healthy ping) |

<table>
  <tr>
    <td align="center" valign="top" width="33%">
      <a href="assets/screenshots/devices.png"><img src="assets/screenshots/devices.png" alt="The Devices page: 19 devices with address, maker, type, risk and a one-line verdict"/></a><br/>
      <sub><b>Devices</b>: every device, with its maker, type and a plain verdict</sub>
    </td>
    <td align="center" valign="top" width="33%">
      <a href="assets/screenshots/network-map.png"><img src="assets/screenshots/network-map.png" alt="The Network Map: internet, modem, router, two mesh points and the devices behind each of them"/></a><br/>
      <sub><b>Network Map</b>: what is connected to what</sub>
    </td>
    <td align="center" valign="top" width="33%">
      <a href="assets/screenshots/isp-report.png"><img src="assets/screenshots/isp-report.png" alt="The ISP report: three outages with time and duration, and the diagnosis that the internet link keeps dropping"/></a><br/>
      <sub><b>ISP report</b>: each outage with its time and duration</sub>
    </td>
  </tr>
</table>

<p align="center"><sub>The film and the pictures show an example home network. Click a picture to see it in full size.</sub></p>

---

## Why this exists

A Google Nest speaker connected via Ethernet was winning the STP root bridge election on a local network. Every 30–45 seconds it forced the router to block its own uplink port and reconverge — producing exactly the intermittent drops and DNS failures ISP helpdesks dismiss as "Wi-Fi interference." Tracking it down required five separate tools and produced no shareable evidence.

NetSentinel handles discovery, Layer 2 detection, long-term logging, and report generation in one place — and exports everything in a format a support technician can actually read.

**What it is not:** a replacement for Nmap or Wireshark in expert hands. It covers the everyday jobs people open those tools for (who is on my network, which ports are open, what is flooding it, where the loss starts), puts the answers side by side, and exports to CSV, JSON and Nmap XML when you want to go deeper.

---

## Install

**Windows** — three options:

[<img src="https://get.microsoft.com/images/en-us%20dark.svg" alt="Get it from Microsoft" height="52"/>](https://apps.microsoft.com/detail/9NZ124C7HJWS)

```powershell
winget install NetSentinel.NetSentinel
```

Or download the installer from the [latest release](https://github.com/ossianericson/netsentinel/releases/latest).

**Linux** — two packages in the [latest release](https://github.com/ossianericson/netsentinel/releases/latest), both for 64-bit PCs:

| Your system | File | How |
|---|---|---|
| Ubuntu 22.04, Debian 12, Linux Mint 21 and newer | `netsentinel_…_amd64.deb` | Open it, or `sudo apt install ./netsentinel_*_amd64.deb`. NetSentinel is in the menu then |
| Fedora, Arch, openSUSE and others | `NetSentinel-…-x86_64.AppImage` | Allow it to run as a program (file manager › Properties), then start it. Nothing happens? Install `fuse3` |

NetSentinel itself never needs `sudo`. The pages that listen to the network ask a small helper that can do nothing else ([how it works](docs/spikes/linux-network-helper.md)). With the `.deb` it is there for administrators; the AppImage asks for an administrator's password when you click **Allow listening**.

**macOS** — download `NetSentinel-macOS.zip` from the [latest release](https://github.com/ossianericson/netsentinel/releases/latest).

**From source**, on every system:

```bash
git clone https://github.com/ossianericson/netsentinel
cd netsentinel
pip install -r requirements.txt   # Python 3.11 or newer
python app.py          # with sudo for the pages that capture packets
```

Layer 2 features (STP detection, ARP monitor, broadcast storm analysis) require [Npcap](https://npcap.com) on Windows; macOS has what they need, and so does Linux. See [platform setup notes](docs/contributing.md#platform-setup) for full details.

### From v2.9.4 or older

On Linux NetSentinel was one file until v2.9.4. It kept its history beside itself, and with `sudo` everything belonged to root. To take both along, end NetSentinel, go to the folder of the old file and run:

```bash
mkdir -p ~/.config/NetSentinel
sudo install -o "$USER" -m 600 NetSentinel.db ~/.config/NetSentinel/
sudo install -o "$USER" -m 600 /root/.config/NetSentinel/NetSentinel.conf ~/.config/NetSentinel/   # only if you used sudo
```

---

## Is it safe to run?

**It changes nothing on your network by itself.** Scans read; they do not configure devices, and NetSentinel never changes your DNS or router settings. It acts only when you ask: blocking an app in Windows Firewall, sending Wake-on-LAN, or running hooks and schedules you set up. The Security Audit tools do send probes, and Login Test makes real SSH login attempts, so use them only on devices you own or may test.

**Administrator and Npcap only where needed.** Port scans, OS detection and packet capture need raw network access; the menu marks those pages **admin** or **Npcap**, and everything else runs as a normal user. Npcap is not bundled; install it from [npcap.com](https://npcap.com) only if you want those tools.

**No telemetry, no account, no cloud backend.** A few connections happen on their own: an update check (GitHub), a speed-test server list, and internet checks and pings while the app runs. The rest happen only when you use a feature, such as a CVE lookup (product name and version only). One lookup is on by default and worth knowing: devices the offline vendor database does not recognise are looked up at `api.macvendors.com`, which receives their MAC address; turn it off under Settings → Monitoring → Network Scanning. Every service, when it is used and what it receives is listed in the [privacy policy](PRIVACY.md).

**Passwords stay in your OS keychain** (Windows Credential Manager, macOS Keychain, libsecret), not in plain files. The REST API is off by default and listens only on this PC unless you allow network access.

**Check what you download.** Each release has a `SHA256SUMS.txt` and a Sigstore (cosign) signature for the Windows installer and MSIX, and is scanned on VirusTotal; [SECURITY.md](SECURITY.md#verifying-a-release) shows how to verify. The Microsoft Store version is signed by Microsoft.

→ [Privacy policy](PRIVACY.md) &nbsp;·&nbsp; [Security policy and threat model](SECURITY.md)

---

## Features

Entries marked **†** need Administrator (Windows) or `sudo` (macOS); on Windows the ones that capture or send packets themselves also need [Npcap](https://npcap.com). On Linux no page needs `sudo`: port scans and device discovery work as a normal user, and the pages that capture say at the top how to allow it. Everything else runs as a normal user. The [feature reference](docs/feature-reference.md) lists the requirement of every page.

### Discover

- **Device discovery** — every device's name, IP, MAC, vendor, type, and risk level; vendor lookup via a curated local table, the IEEE's list of 54,000 address ranges, and a live API fallback
- **Network topology map** — interactive Cytoscape.js diagram; upgrades to a mesh tree when Deco credentials are configured
- **Wi-Fi scan** — hidden SSIDs, rogue APs, WPS-enabled networks, co-channel interference, signal levels
- **DHCP lease inventory** — lists active leases from the OS lease table (for rogue-server detection, see DHCP Rogue Monitor under Audit)
- **Full device discovery †** — parallel ARP + ICMP + TCP SYN + mDNS sweep

### Monitor

- **Background stability logger** — continuous ping/RTT/jitter/DNS logging; timestamped CSV evidence; unattended for hours or days
- **Availability history** — persistent UP/DEGRADED/DOWN charts per device with 1 h / 12 h / 24 h / 7 d zoom
- **Live bandwidth chart** — 60-second rolling upload/download per interface
- **Active connections** — process-to-socket map with one-click firewall block/unblock per process
- **IoT behaviour baseline †** — learns normal traffic per IoT device; alerts on port scans, new destinations, and traffic rate spikes
- **TLS certificate monitor** — hourly expiry checks per host; 30-day pre-expiry alerts
- **Per-device bandwidth †** — rx/tx rates per device from live packet capture; on a switched network that is mostly this PC's own traffic unless it sits on a mirror port
- **802.11 monitor mode †** — passive frame capture: probe requests, association frames, deauth frames

### Diagnose

- **Service diagnostics** — DNS/TCP/HTTPS/ICMP/traceroute probes for streaming/gaming services or any custom hostname; failure-layer classification (device → local_network → dns → isp → routing → remote_outage → filtered)
- **DNS benchmarking** — compares your system resolver against Cloudflare, Google, and Quad9 (or the resolvers you set under Probe Targets) simultaneously; includes DNS leak test
- **Probe targets** — Settings → Monitoring → Probe Targets sets the hosts, DNS resolvers and web addresses that every connectivity check, the DNS benchmark, the logger and background monitoring test against, for networks where the defaults are blocked; your system DNS is never changed ([details](docs/feature-reference.md#settings))
- **Speed test** — 3-tier engine: Ookla CLI → speedtest-cli → pure-Python fallback; always works, no forced dependencies
- **STP root bridge detection †** — captures BPDUs; identifies which device claims the root bridge election on your segment
- **Broadcast storm detection †** — measures flood levels; pinpoints the source device
- **ARP spoofing detection †** — watches for IP–MAC conflicts that indicate an active MITM attack

### Report

- **Network grade A–F** — benchmark across uptime, latency, jitter, DNS speed, download speed, STP health, storm level, and device safety; compared to a "perfect home network" baseline
- **ISP Accountability Report** — traceroute hop table, DNS latency, and timestamped outage log as a standalone HTML file for support escalation

### Audit

- **CVE lookup** — matches discovered service versions against the affected ranges in the NVD database, and says "possible" when a patched build may already have the fix
- **Threat intelligence and risk scoring** — threat-intelligence blocklists, optional AbuseIPDB checks for any public IP, plus a per-device risk score
- **Rogue DHCP detection †** — finds DHCP servers on the wire that are not yours
- **Windows shares (SMB)** — lists shares that other devices expose
- **Port scan (TCP and UDP) †** — half-open TCP scan and UDP scan, with a list of the ports that matter; a plain connect scan works without admin rights
- **OS fingerprinting †** — infers operating system and version from probe responses; reuses prior port-scan results rather than re-scanning
- **Login test †** — signs in to devices you own with your SSH key and lists users, services and missing updates

### Automate

- **REST API** — read-only local HTTP API at `http://127.0.0.1:8765`; query devices, alerts, and uptime from Home Assistant or scripts
- **MQTT / Home Assistant** — Discovery payloads, configurable broker, OS-keychain credentials
- **Automation hooks** — shell command triggers on device-down, high RTT, and new-device events

### Hardware integrations

10 bundled plugins cover TP-Link Deco, Ubiquiti UniFi, AVM FRITZ!Box, ZTE 5G modem, MikroTik, OpenWrt, Netgear, ASUS, Synology routers, and Home Assistant. They tell the app the names of your devices, and on most routers their Wi-Fi band. Deco and ZTE run on the author's own network; the others are checked against simulated devices, so [tell us](https://github.com/ossianericson/netsentinel/issues/new/choose) how yours does. Any Python script that implements `get_info()` and `get_status()` becomes an integration too.

→ **[Hardware integrations reference](docs/hardware-plugins.md)**

---

## For educators and students

Every result maps directly to a protocol covered in CompTIA Network+ and CCNA curricula. Concepts visible in real time on your own network:

- **ARP** — ARP Spoof Watch shows every request and reply; the device table shows your current MAC-to-IP mapping
- **STP** — Rogue Bridge tab captures BPDUs; identifies root bridge, port roles, and reconvergence timing
- **DNS** — **DNS & Stability** graphs resolver latency live; DNS leak test shows which resolver handles your queries
- **TCP** — Port Scanner and Active Connections show handshake outcomes and live socket states per process
- **DHCP** — DHCP Lease Inventory parses the OS lease table; DHCP Rogue Monitor separately flags unauthorized DHCP servers on the wire
- **ICMP** — Network Logger and Availability History plot RTT and packet loss across days or weeks

<p align="center">
  <img src="assets/screenshots/protocol-visualizer.gif" alt="Protocol Visualizer — animated packet trace" width="720"/>
</p>

**Built-in reference material:**
- **Protocol Visualizer** — 10-protocol animated diagrams (ARP, DNS, TCP, DHCP, STP, OSPF, NAT, VLAN, TLS, ICMP) using real scan data from your own network (not placeholder addresses)
- **Lab / Scenario Mode** — ten guided exercises with progressive hints, solution reveal, and exportable HTML result reports; earned badges and per-certification objective coverage in the Achievements panel
- **IP subnet calculator** with CIDR reference and subnetting examples
- **35-term networking glossary** accessible via the help button from any page

---

## Quality

**12,763 automated tests** across 784 test files — detection logic, metric storage, version consistency, UI wiring, encoding hygiene, and CodeQL-prevention gates. All tests are offline; no real network traffic or live devices required.

```bash
python -m pytest tests/ -v --tb=short
```

**Chaos-tested.** A robot clicks through the real app for hours, at random. The longest run (2026-09-20/21) lasted 14 h 54 min and made 34,091 interactions with zero crashes; the latest (2026-12-15/16, v2.7.5) lasted 7 h 57 min, also clean, and checked that all 69 pages it targeted were really reached. Every run, including the one that was not clean, is in the [run log](docs/chaos-testing.md#run-log).

**Every commit gated by:** `ruff` (unused imports/variables) · `mypy` (module type errors) · `pip-audit` (dependency CVEs) · a start-up test of the real app · CodeQL static analysis on every push.

---

## Architecture

Three strict layers: `modules/` holds all detection logic with zero PyQt imports; `workers/` are QThread wrappers that emit signals and never touch UI state; `ui/` reads from MetricStore and never writes to it directly. Every file write goes through `get_app_data_dir()` — the installed binary lives in a read-only `Program Files` directory.

→ **[Architecture reference](docs/architecture.md)** — design decisions, module inventory, worker table, test architecture

---

## Contributing

| Track | What it requires | Where to start |
|---|---|---|
| Report a wrong result or a false alarm | Nothing but the app | [Open an issue](https://github.com/ossianericson/netsentinel/issues/new/choose) |
| Add a rogue device signature | Edit one JSON file, no Python | [offenders.json schema](CONTRIBUTING.md#track-1--add-a-rogue-device-signature-no-python-required) |
| Submit a hardware plugin | Python script, two functions | [Hardware plugin guide](docs/hardware-plugins.md#submitting-a-plugin) |
| Code contribution | Full dev setup | [Contributing guide](CONTRIBUTING.md) and issues labelled [good first issue](https://github.com/ossianericson/netsentinel/labels/good%20first%20issue) |

Questions and ideas are welcome in [Discussions](https://github.com/ossianericson/netsentinel/discussions).

---

## Changelog

See [CHANGELOG.md](CHANGELOG.md) for the full release history.

### v2.9.5 (current)

- **"Could not listen" is not "quiet":** Bandwidth Usage, App Traffic, IoT Behaviour and the live views say when they may not listen to the network. They looked as if nothing was going on
- **Fast connections:** Bandwidth Usage, App Traffic and Broadcast Storm keep up with much faster ones, and say so when packets came too fast to count
- **More makers known:** the maker of a device comes from the IEEE's current list, with small makers too. A few devices show another maker than before, mostly because the company was renamed
- **Modem signal and speed together:** automatic speed tests are saved with the 4G/5G signal of your modem, and the page of a device says why its last check failed
- **Linux:** a `.deb` for Ubuntu and Debian and an AppImage for every other Linux, instead of one file. NetSentinel needs no `sudo` any more ([how to take your history along](https://github.com/ossianericson/netsentinel#from-v294-or-older)) and can start when you log in. Network Map no longer closes the app on current Ubuntu versions

Coming from v2.8.0 or older? Some figures change because they were wrong before; the [changelog](https://github.com/ossianericson/netsentinel/blob/main/CHANGELOG.md) of v2.9.1 lists which.

**macOS:** v2.8.0 kept its history inside the app. To keep it, copy `NetSentinel.app/Contents/MacOS/NetSentinel.db` to `~/Library/Application Support/NetSentinel/` before you replace the app.

---

## About

**NetSentinel — Network Security Scanner & Connectivity Monitor**

NetSentinel will always remain free and open source.

If you find this tool valuable, please consider supporting:

- **[Wikipedia](https://donate.wikimedia.org/)** — free knowledge for everyone
- **[Electronic Frontier Foundation](https://eff.org/donate)** — protecting digital rights

Built by **Ossian Ericson** · [GitHub](https://github.com/ossianericson/netsentinel)

> **Disclaimer:** For use on networks you own or have explicit authorization to test.

---

## License

The code is under the MIT licence — see [LICENSE](LICENSE). The ready-made programs also contain [PyQt6](https://www.riverbankcomputing.com/software/pyqt/), which is under version 3 of the GNU GPL, so a program as a whole is passed on under that licence. The licence texts of PyQt6 and Qt are inside, and on Linux that of the two fonts (SIL Open Font License).
