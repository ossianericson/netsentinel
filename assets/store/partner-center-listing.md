# Partner Center — Store listing copy

Paste-ready text for **Product → Store listings → English (United States)**.
Every field below is within its Partner Center limit; counts are in
`assets/store/check_listing_lengths.py`. Screenshot upload order is in
`docs/internal/screenshot-shot-list.md`.

Positioning note: the previous copy led with ZTE 5G modem and TP-Link Deco
specifics — hardware almost no visitor owns. This leads with device discovery,
fault diagnosis and security audit, and demotes vendor hardware to one line.

---

## Short description

> Limit 1,000. Only the first ~150 characters show in search results and tiles,
> so the hook has to land early.

```
Find every device on your network, catch the faults that cause dropouts, and prove an outage to your ISP — all in one local app. NetSentinel scans your LAN, identifies each device by vendor and model, watches for rogue hardware and attacks, and records timestamped evidence you can hand to support. No account, no cloud, no telemetry.
```

---

## Description

> Limit 10,000. Partner Center renders plain text — blank lines separate
> paragraphs, and bullets are literal characters.

```
NetSentinel replaces a shelf of separate utilities with one desktop application. It finds what is on your network, explains what is going wrong in plain English, and produces evidence you can act on.

Everything runs on your PC. There is no account, no cloud backend and no telemetry. Every internet service it uses is listed, with the reason, in the privacy policy.


WHAT IT ANSWERS

• "What is that unknown device on my Wi-Fi?" — a full inventory with IP, MAC, hostname, vendor, model and risk level for every device.

• "Why does my internet drop every 30 seconds?" — captures spanning-tree frames and names the devices that compete for the root bridge role, a classic cause of repeating short outages.

• "Is it my ISP or my router?" — a hop-by-hop ping chain isolates where the loss actually starts, then states a plain-English verdict.

• "How do I prove this outage?" — the ISP Accountability Report puts the route, DNS latency and a timestamped outage log in a single HTML file for a support ticket, with packet loss per hop after a Hop-by-Hop Trace.

• "Is anything exposed?" — port scanning, OS fingerprinting, CVE lookup, TLS certificate expiry checks and SSH login testing, with a letter grade summarising your posture.

• "Something is slow but I do not know what" — one click sequences DNS, broadcast-storm, spanning-tree and ISP checks, then reports findings ranked by likely cause.


DISCOVER

• Device inventory — devices found by a ping sweep and ARP, named via mDNS, NetBIOS and DHCP; vendor and model identified from the MAC address
• Network topology map — an interactive diagram of how your devices actually connect
• Wi-Fi scanner — hidden SSIDs, rogue access points, WPS-enabled networks, co-channel interference and signal levels
• DHCP lease inventory and DNS zone mapping
• Wi-Fi signal heatmap — import a floor plan and map coverage room by room


MONITOR

• Network Logger — continuous ping, RTT, jitter and DNS logging to timestamped CSV; runs unattended for hours or days
• Availability history — UP / DEGRADED / DOWN charts per device with 1 hour to 7 day zoom
• Live bandwidth and per-application traffic breakdown
• Active connections — which process owns which socket, with one-click firewall block
• Syslog receiver and SNMP trap receiver
• Alerts by desktop toast, email, webhook, Pushover, ntfy or Telegram


DIAGNOSE

• One-click "What's Wrong?" triage across DNS, storm, spanning-tree and ISP checks
• Root cause correlator — ranks findings and gives a single overall verdict
• Service diagnostics — DNS, TCP, HTTPS, ICMP and traceroute probes against streaming and gaming services or any hostname, classifying which layer failed
• Broadcast storm analyser — measures flood levels and names the offending device
• ARP spoof watch — real-time detection of the IP-to-MAC conflicts that indicate an active man-in-the-middle


SECURITY AUDIT

• SYN and UDP port scanning with service banner grabbing
• OS fingerprinting and CVE lookup against discovered service versions
• TLS certificate monitoring with 30-day pre-expiry warnings
• Login test over SSH with your own key, on devices you own (no password is asked for or stored)
• Threat-intelligence blocklists, optional AbuseIPDB reputation checks and a per-device risk score
• Rogue DHCP server detection and SMB share enumeration


LEARN

• Protocol visualizer — animated, step-by-step diagrams of ten protocols (ARP, DNS, TCP, DHCP, STP, OSPF, NAT, VLAN, TLS, ICMP) drawn with your own network's real addresses, not textbook placeholders
• Lab mode — guided exercises mapped to CompTIA Network+ and CCNA objectives, with hints, solutions and exportable HTML results
• A subnet calculator and a networking glossary reachable from any page


AUTOMATE

• Read-only REST API (local only unless you allow network access)
• MQTT publishing with Home Assistant discovery
• Shell command hooks on device-down, high-latency and new-device events
• Scheduled scans and scheduled report delivery
• Hardware integrations for TP-Link Deco, Ubiquiti UniFi, AVM FRITZ!Box, MikroTik, OpenWrt, Netgear, ASUS and Synology routers, Home Assistant and ZTE 5G modems


REQUIREMENTS

NetSentinel is free and open source under the MIT licence.

Most passive features work with no special privileges. Active scanning — port scans, OS detection and login testing — requires running as Administrator. Layer 2 features — spanning-tree detection, broadcast storm analysis, ARP spoof watch and 802.11 monitor mode — additionally require Npcap (free, from npcap.com), which is not bundled.

Use it only on networks you own or are explicitly authorised to test.
```

---

## What's new in this version

> Limit 1,500. Keep it user-facing — no rule numbers, no file paths.

```
• Pages that may not listen to the network say so. Bandwidth Usage, App Traffic and IoT Behaviour looked as if nothing was going on.

• Bandwidth Usage, App Traffic and Broadcast Storm keep up with much faster connections, and say so when packets came too fast to count.

• More makers are known: the list is the IEEE's current one, with small makers too. A few devices show another maker than before, mostly because the company was renamed.

• Network Map opens with the view that you used last.

• Automatic speed tests are saved with the 4G/5G signal of your modem.

• Hardware: the page of a device says why its last check failed, for example because no password is saved.
```

---

## Product features

> Up to 20 entries, 200 characters each. Rendered as the "Features" list near
> the top of the listing — these get read far more than the description body.

```
Full device inventory — IP, MAC, hostname, vendor, model and risk level for everything on your LAN
Interactive network topology map showing how your devices actually connect
One-click "What's Wrong?" diagnosis with plain-English findings and a ranked root cause
ISP Accountability Report — traceroute, packet loss and outage log exported as evidence for a support ticket
Rogue bridge detection — finds the device stealing spanning-tree root and causing repeated short dropouts
Broadcast storm analyser that names the flooding device from packet-level evidence
ARP spoof watch — real-time detection of man-in-the-middle IP/MAC conflicts
Security audit — SYN/UDP port scan, OS fingerprint, CVE lookup, TLS expiry and SSH login testing
Network grade A–F across uptime, latency, jitter, DNS speed and device safety
Continuous stability logging to timestamped CSV — runs unattended for days
Wi-Fi scanner for hidden SSIDs, rogue APs, WPS and co-channel interference
Wi-Fi signal heatmap over an imported floor plan
Live bandwidth, per-app traffic and process-to-socket connection mapping
Protocol visualizer — ten animated protocol walkthroughs using your own network's real addresses
Lab mode with guided exercises mapped to CompTIA Network+ and CCNA objectives
Alerts via desktop toast, email, webhook, Pushover, ntfy or Telegram
Read-only REST API (local only unless you allow network access) and MQTT publishing with Home Assistant discovery
Hardware integrations for Deco, UniFi, FRITZ!Box, MikroTik, OpenWrt, Netgear, ASUS and Synology routers
Offline geolocation mapping with no API key required
No account, no cloud backend, no telemetry
```

---

## Search terms

> Up to 7 terms, 30 characters each. These are invisible to visitors and exist
> only to widen search matching, so they deliberately avoid words already
> prominent in the title and description.

```
who is on my wifi
internet keeps dropping
ip scanner
nmap gui
wifi analyzer
packet sniffer
network mapper
```

Dropped from the previous set: `network analyzer` (near-duplicate of `network mapper`,
and "analyser" already appears in the description) and `bandwidth monitor` (both words
are already prominent in the copy, so the slot bought nothing). Added
`internet keeps dropping` — the symptom a non-technical visitor actually types, and none
of those three words appear in the title or short description — and `wifi analyzer`, the
category name people search when they don't know the tool exists.

---

## Screenshot captions

> 200 characters each. Upload in this order: only the first two or three are seen
> without scrolling, so they carry the question, the devices and the map. **Taken for
> v2.9.4 on 2026-12-27** (2048 × 1152, an example home network), in
> `store_screenshots/v2.9.4/`. How they were made and what each must show:
> `docs/internal/screenshot-shot-list.md`.

| # | File | Caption |
|---|---|---|
| 1 | `01_whats_wrong.png` | Internet slow or dropping? Pick the symptom. NetSentinel tests every link from your PC to the internet and says which one fails and what to do first. |
| 2 | `02_devices.png` | Every device on your network with its maker, type and address, and a plain sentence that says whether it needs your attention. |
| 3 | `03_network_map.png` | See how it is all connected: internet, modem, router, mesh points and the devices behind each of them. |
| 4 | `04_network_logger.png` | Leave the logger running and every dropout gets a time and a duration: evidence for your internet provider. |
| 5 | `05_home.png` | Your network at a glance: overall health, what happened this week and the one thing to do next. |
| 6 | `06_security_overview.png` | One security page: open ports, known vulnerabilities, certificates and exposure to the internet, with a single grade. |
| 7 | `07_wifi_networks.png` | See which Wi-Fi networks share your channel and slow you down, on 2.4, 5 and 6 GHz. |
| 8 | `08_speed_test.png` | Speed tests over time show a pattern instead of one reading. With a supported 5G modem, signal quality is saved with each test. |
| 9 | `09_protocol_viz.png` | Learn how networks work: ARP, DNS, TCP, DHCP and six more protocols, step by step, with the addresses of your own network. |
| 10 | `10_lab_mode.png` | Ten guided exercises on your own network, mapped to CompTIA Network+ and CCNA topics. |

Left out compared with the set of 2026-12-09: the geolocation map and the threat-intelligence
list. They look dramatic, but show addresses from a public blocklist, not the visitor's network.

---

## Trailer

> The Store plays the trailer at the top of the page only when the 16:9 super hero art is
> uploaded too; that picture is shown when the trailer has ended and must not contain any text.
> **Made for v2.9.4 on 2026-12-28.** The film (53 s, silent) and its thumbnail are not in the
> repository, because of their size.

| Field | Value |
|---|---|
| Trailer title (255) | `NetSentinel: is it your router or your internet provider?` |
| 16:9 super hero art | `SuperHeroArt-3840x2160.png` (source: `SuperHeroArt.svg`) |

---

## Other listing fields

| Field | Value |
|---|---|
| Short title (50) | `NetSentinel` |
| Copyright and trademark info | `© 2026 Ossian Ericson. MIT licence.` |
| Developed by | `Ossian Ericson` |
| Privacy policy URL | `https://github.com/ossianericson/netsentinel/blob/main/PRIVACY.md` |
| Website | `https://ossianericson.github.io/netsentinel` |
| Support contact info | `https://github.com/ossianericson/netsentinel/issues` |
| Additional system requirements | `Active scanning requires running as Administrator. Layer 2 features (spanning-tree detection, broadcast storm analysis, ARP spoof watch, 802.11 monitor mode) additionally require Npcap from npcap.com, which is not bundled.` |

**Website** points at the documentation site rather than the source repository — a docs
site converts better for non-developer visitors. It is built with MkDocs (`mkdocs.yml`) and
published from the `gh-pages` branch; `exclude_docs` in `mkdocs.yml` keeps `internal/` and
`spikes/` off it.

**This file is hand-maintained.** Neither `/bump` nor `bump_version.py` edits it: after a
release, update "What's new in this version" here. The workflow "Microsoft Store upload"
puts it and "Description" into the update (`docs/internal/store-upload.md`); paste any other
changed field into Partner Center yourself.
