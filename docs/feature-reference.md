# Feature Reference

Complete list of all NetSentinel pages and features, organised by navigation section. **Admin** means the feature requires running as Administrator (Windows) or with `sudo` (macOS). **Npcap** means the feature listens to the network: Windows also needs [Npcap](https://npcap.com) for that. On Linux no page needs `sudo`: with the `.deb` administrators may listen at once, the AppImage asks for a password when you click Allow listening, and as a snap it needs one command once. A snap cannot do three things: WiFi Networks, Active Connections and Login Test.

---

## Getting Started

| Feature | What it does | Requirements | Key module |
|---|---|---|---|
| **Dashboard** | Configurable tile dashboard — uptime, RTT, speed, alerts, top talkers, recent events. Drag to reorder; layout persists. | — | `ui/pages/overview_page.py` |
| **Speed Test** | 3-tier cascade: Ookla CLI → speedtest-cli → pure-Python. Saves 20 modem signal fields per test; click a history row to restore the signal panel. | — | `modules/speed_tester.py` |
| **DNS & Stability** | Live latency graph; benchmarks Cloudflare, Google, Quad9 and your system resolver side-by-side; DNS leak test shows which resolver handles your queries. | — | `modules/dns_correlator.py` |
| **Home** | "Since you were last here" banner (new devices, outages); "What to do next": one next step after each scan; weekly digest; health score card. | — | `ui/pages/home_page.py` |
| **What's Wrong?** | One-click root-cause diagnosis. Symptom tiles: slow internet, dropping connection, no connection, service unreachable. Sequences DNS, storm, STP, and ISP checks and surfaces a prioritised plain-English finding. | — | `ui/pages/diagnosis_page.py` |
| **Troubleshoot** | Pick a symptom in everyday words; it opens the right tool with the context already set. | — | `ui/pages/troubleshoot_page.py` |

---

## Discover

| Feature | What it does | Requirements | Key module |
|---|---|---|---|
| **Devices** | Full device inventory with IP, MAC, hostname, vendor, type, and risk level. Segment filter pills (colour-coded /24 subnets). Persistent device map — pinned and recently-seen offline devices stay visible. Right-click: Port Scan, Wake-on-LAN, How to Fix, Label Device. | — | `ui/pages/inventory_page.py` |
| **Network Map** | Cytoscape.js interactive topology map with drag-to-reposition, lock layout, and classic matplotlib fallback. Mesh-aware: Deco node assignment shown when credentials are configured. | — | `ui/pages/network_map_page.py` |
| **WiFi Networks** | 802.11 network enumeration: hidden SSIDs, rogue APs, WPS-enabled networks, co-channel interference, signal levels, connected client list. | — | `modules/wifi_scanner.py` |
| **Network Info** | This PC's own setup: IP address, gateway, DNS servers, DHCP lease and every adapter — the same facts as `ipconfig /all`. | — | `ui/tabs_network.py` |
| **WiFi Heatmap** | Floor plan import; per-BSSID IDW signal interpolation; PNG export. | — | `modules/wifi_heatmap.py` |
| **DHCP Leases** | Parses the OS DHCP lease table into a live view of active leases. (Rogue-server detection is a separate feature — see DHCP Rogue Monitor under Security Audit.) | — | `modules/dhcp_lease_scanner.py` |
| **DNS Zone Map** | DNS zone enumeration via AXFR and mDNS. | — | `modules/dns_zone_scanner.py` |
| **Home Automation** | Home Assistant device state display via REST API integration. | — | `ui/pages/home_automation_page.py` |

---

## Monitor

| Feature | What it does | Requirements | Key module |
|---|---|---|---|
| **Monitor Status** | Aggregated view of all monitoring streams — health score, ARP watch, live bandwidth, scheduled scans. | — | `ui/pages/monitor_overview_page.py` |
| **Network Logger** | Unified chronological log combining RTT, 5G modem, mesh, syslog, and SNMP trap streams. Source toggle bar. Emits `live_challenge_detected` → Lab Mode. | — | `ui/pages/log_hub_page.py` |
| **Network Timeline** | Chronological event log across all monitoring sources with source-colour coding. | — | `ui/pages/timeline_page.py` |
| **Live Bandwidth** | 60-second rolling upload/download chart per interface. | — | `ui/pages/live_bandwidth_page.py` |
| **App Traffic** | Per-host protocol breakdown (Web/DNS/Streaming/Gaming/VPN/P2P) via port heuristics. CDN tagging (Netflix, YouTube, Twitch, Disney+). | Admin + Npcap | `modules/app_traffic_classifier.py` |
| **Active Connections** | Process-to-socket map with one-click firewall block/unblock per process. | — | `modules/process_monitor.py` |
| **Availability History** | Persistent RTT and UP/DEGRADED/DOWN charts per device with 1 h / 12 h / 24 h / 7 d zoom. | — | `modules/availability_monitor.py` |
| **Inventory Changes** | Log of devices joining and leaving, with going down, slow answers and recovering one click away, and filters by event and time window. **Compare Scans** diffs any two scans (added/removed devices) and exports the diff as CSV. | — | `ui/pages/inventory_page.py` |
| **Bandwidth Usage** | Per-device traffic rates (bits per second) from packet capture. On a switched network it sees mostly this PC's own traffic and broadcasts. | Admin + Npcap | `modules/bandwidth_monitor.py` |
| **Service Heartbeat** | TCP/HTTP/HTTPS probe per configured service. Alerts on failure. "Diagnose →" action opens Service Diagnostics pre-loaded for that service. | — | `modules/service_monitor.py` |
| **Service Diagnostics** | DNS/TCP/HTTPS/ICMP/traceroute probes for streaming/gaming services or any custom hostname. Failure-layer classification: device → local_network → dns → isp → routing → remote_outage → filtered (silent TCP blocking despite healthy ICMP — firewall/VPN/ISP signature). | — | `modules/service_diagnostics.py` |
| **IPv6 Devices** | IPv6 neighbor discovery via NDP and ping sweep. | — | `modules/utils_platform.py` |
| **Uptime & SLA** | Uptime percentage per device; availability history charts. Phones, tablets and watches are marked "SLEEPS" instead of being rated. | — | `modules/metric_store_queries_uptime.py` |
| **Syslog Viewer** | UDP syslog message receiver, parser, and viewer. | — | `modules/syslog_receiver.py` |
| **SNMP Trap Receiver** | SNMP trap listener with structured event display. | — | `modules/snmp_trap_receiver.py` |

---

## Reports

| Feature | What it does | Requirements | Key module |
|---|---|---|---|
| **Network Grade** | A–F grade across 8 dimensions: uptime, latency, jitter, DNS speed, download speed, device safety, STP health, storm level. Compared against a "perfect home network" baseline. Any failing check caps the grade at C. | — | `modules/network_benchmark.py` |
| **Network Health Report** | Ambient health score with sparkline; per-dimension breakdown; trend over time. | — | `modules/health_score.py` |
| **Network Doc** | One-click HTML network documentation snapshot: topology diagram, devices, open ports, certificates. | — | `modules/net_doc_generator.py` |
| **IP Calculator** | IPv4 subnet calculator with CIDR reference panel; first/last address, broadcast, host count, mask. | — | `ui/pages/ip_calculator_page.py` |
| **Notifications** | Alert channel configuration (Toast, Email, Webhook, Pushover, Ntfy, Telegram), alert rules (including one alert when the internet connection goes down), escalation policy, weekly digest, alert history log with delivery status. | — | `modules/notification_router.py` |
| **Shareable Card** | Exports a 520×300 diagnostic card (grade, ISP, top 3 findings) as PNG, clipboard image, or standalone HTML. | — | `modules/diagnostic_card.py` |

---

## Analysis

| Feature | What it does | Requirements | Key module |
|---|---|---|---|
| **Broadcast Storm** | Measures broadcast and multicast flood levels; identifies the source device. | Admin + Npcap | `modules/storm_analyser.py` |
| **Rogue Bridge (STP)** | Captures BPDUs; identifies which device acts as root bridge and warns when two do at the same time. The cause of periodic 30–45 s reconnection drops. | Admin + Npcap | `modules/stp_detector.py` |
| **IoT Behaviour** | Learns normal traffic per IoT device; alerts on port scans, new destinations, and traffic rate spikes. | Admin + Npcap | `modules/iot_baseline.py` |
| **802.11 Monitor** | Passive 802.11 frame capture — probe requests, association frames, EAPOL. | Admin + Npcap | `ui/pages/wifi_monitor_page.py` |
| **ARP Spoof Watch** | Watches for IP–MAC mapping conflicts that indicate a MITM attack in progress. | Admin + Npcap | `modules/arp_monitor.py` |
| **Hop-by-Hop Trace** | MTR-style hop table with per-hop RTT and packet loss. | — | `modules/network_diagnostics.py` |
| **SNMP Device Info** | SNMP MIB-II poller for device sysDescr, sysName, interface counters. | — | `modules/snmp_poller.py` |
| **Port Scanner** | TCP connect scan of the 27 most common ports on one host. No admin needed. For a SYN scan of a few hundred ports, see Port Scan (TCP). | — | `modules/port_scanner.py` |
| **Tools & Wake-on-LAN** | Wake-on-LAN magic packet; ping sweep; interface info; network benchmark. | — | `modules/utils.py` |
| **Geolocation Map** | Plots internet-facing IPs on an offline world map using MaxMind GeoLite2-City. No API key, no external calls. | — | `modules/geo_locator.py` |
| **Trend Forecasts** | OLS regression over RTT/loss/jitter with ETA-to-threshold predictive alerting. | — | `modules/trend_analyser.py` |
| **Root Cause Correlator** | Prioritised plain-English findings from full scan data. Global verdict: "Your internet is slow because..." | — | `modules/root_cause_correlator.py` |

---

## Automation

| Feature | What it does | Requirements | Key module |
|---|---|---|---|
| **Automation Hooks** | Shell command triggers on network events: device down, high RTT, new device discovered, alert fired. | — | `modules/automation_hooks.py` |
| **Scheduled Scans** | Configurable scan schedule; results persist in MetricStore. | — | `modules/scheduler.py` |
| **Custom Triggers** | Expression builder for alerting conditions beyond the built-in ruleset. | — | `modules/trigger_expression.py` |
| **MQTT / Home Assistant** | MQTT broker client with Home Assistant Discovery payloads; OS-keychain credentials; test publish. | — | `modules/mqtt_publisher.py` |
| **REST API** | Read-only Flask API at `http://127.0.0.1:8765`; API key in OS keychain; `/devices`, `/alerts`, `/uptime`, `/health` endpoints. | — | `modules/rest_api.py` |
| **Config Snapshots** | Structured diff of device inventory between two points in time. | — | `modules/config_baseline.py` |
| **Maintenance Windows** | Alert suppression per device or fleet-wide during scheduled maintenance. | — | `modules/maintenance_window.py` |

---

## Security Audit

Port Scan (TCP), Port Scan (UDP), Login Test, OS Detection, Full Device Discovery and DHCP Rogue Monitor require running as Administrator, and Npcap for the packet-level ones, or with `sudo` on macOS; the menu marks them **admin**. On Linux only DHCP Rogue Monitor needs `sudo`. The other pages run without elevation.

| Feature | What it does | Key module |
|---|---|---|
| **Security Overview** | Aggregate security findings dashboard: rogue devices, open ports, CVEs, exposure score, TLS status. | `ui/pages/security_overview_page.py` |
| **Port Scan (TCP)** | SYN stealth scan of a few hundred common ports (or all 65,535) — half-open TCP; faster and quieter than a connect scan. Requires admin and Npcap on Windows; without the rights, Linux makes ordinary connections. | `modules/syn_scanner.py` |
| **Port Scan (UDP)** | UDP scan of common services (DNS, SNMP, NTP, mDNS…). Requires admin and Npcap on Windows; Linux needs no rights for it. | `modules/syn_scanner.py` |
| **CVE Lookup** | Checks the product and version a port scan found (e.g. `OpenSSH 8.9`) against the affected version ranges in the NVD database. Matches are "possible": a patched build can report an old version number. | `modules/cve_lookup.py`, `modules/cve_cpe.py` |
| **CVE Tracker** | Per-device CVE lifecycle: open, mitigated and resolved across scans. | `ui/pages/cve_page.py` |
| **Threat Intel** | ThreatIntelDB: Feodo Tracker, Emerging Threats, NetAPI, URLhaus blocklists; AbuseIPDB v2 lookup (consent-gated, requires own API key). | `modules/threat_intel.py` |
| **TLS & Exposure** | Hourly expiry checks per host; 30-day pre-expiry alerts; OK / EXPIRING / EXPIRED badges. | `modules/tls_checker.py` |
| **Login Test** | Credentialed scan: logs in over SSH with the private key you choose, one attempt. No password is asked for or stored. (Running from source with `paramiko` or `sshpass` installed adds a password field.) | `modules/credentialed_scan.py` |
| **OS Detection** | OS guess from service banners (High confidence), TCP behaviour (Medium) or TTL alone (Low). | `modules/os_fingerprint.py` |
| **Device Risk Score** | Per-device risk scoring across open ports, the kind of device and password logins that Login Test confirmed. The maker does not count. | `modules/risk_scorer.py` |
| **Exposed to Internet** | Lists the ports that programs opened on your router through UPnP, and tells whether your router has its own internet address or shares one (CGNAT). Port forwards set by hand may not be listed. | `modules/internet_exposure.py` |
| **Full Device Discovery** | Parallel ARP + ICMP + TCP SYN + mDNS sweep for maximum census accuracy. | `modules/combined_discovery.py` |
| **Windows Shares (SMB)** | SMB/Windows Share enumeration; flags accessible shares. | `modules/smb_enumerator.py` |
| **Recon Plugins** | Custom Python security checks against the device list. Drop `.py` into `plugins/`; runs in-process. | `modules/plugin_system.py` |
| **Private Endpoint Check** | Checks for RFC 1918 services inadvertently exposed to the broader network segment. | `modules/private_endpoint_checker.py` |
| **Cloud Metadata Probe** | Probes AWS/Azure/GCP IMDS endpoints (`169.254.169.254`, etc.) to detect exposed cloud metadata APIs. | `modules/cloud_metadata.py` |
| **DHCP Rogue Monitor** | Active detection of unauthorized DHCP servers on the segment via a crafted DHCPDISCOVER broadcast. | `modules/dhcp_detector.py` |

---

## Education

| Feature | What it does | Key module |
|---|---|---|
| **Protocol Visualizer** | Animated step-by-step diagrams of 10 protocols: ARP, DNS, TCP, DHCP, STP, OSPF, NAT, VLAN 802.1Q, TLS 1.3, and ICMP traceroute — using real scan data from your own network. CompTIA N+ / CCNA objective badges on each diagram. | `ui/pages/protocol_viz_page.py`, `modules/protocol_animator_extra.py` |
| **Lab Mode** | Ten guided exercises: Find the Rogue Device, Diagnose Slow DNS, Identify the Broadcast Storm Source, Map Your Subnet, Measure Your DNS Resolver Speed, Find an Open Port, Detect a DHCP Conflict, Measure Network Jitter, Identify Device Manufacturers, Read a Network Topology Map. Progressive hints, solution reveal, exportable HTML result reports. Per-scenario completion and best-verdict tracking. Live challenges injected from Network Logger events. | `ui/pages/lab_mode_page.py`, `modules/lab_scenarios.py`, `modules/lab_progress.py` |
| **Lab Achievements** | Fourth Lab Mode panel: earned/locked badge medallions for all 10 exercises plus per-certification (Network+ / CCNA / Security+) objective coverage, driven by the shared curriculum map. Reached from the picker or the completion toast. | `modules/lab_achievements.py`, `modules/curriculum_map.py`, `ui/widgets/lab_scoreboard.py` |
| **Feature Guide** | Searchable catalog of all 89 features across 8 groups with filter bar and direct Open buttons. | `ui/pages/discover_page.py` |
| **Help & Reference** | Per-page help popovers (? button). 35-term networking glossary accessible from any page. "Common Scenarios" lookup table mapping 17 user goals to the correct feature. | `ui/help.py` |

---

## Extend

| Feature | What it does | Key module |
|---|---|---|
| **Hardware** | Central hub for hardware integration plugins. Import, configure, and monitor any plugin. Hub cards with health tracking, circuit breaker, credential management, and plugin log console. | `ui/pages/hardware_integration_page.py` |
| **10 bundled plugins** | TP-Link Deco, ZTE 5G modem, FRITZ!Box, UniFi, OpenWrt, MikroTik, Netgear, ASUS, Synology routers, Home Assistant. What each one needs and shows: [hardware-plugins.md](hardware-plugins.md). | `plugins/` |
| **Plugin authoring** | In-app Write a Plugin tab: API discovery guide, template wizard ("⬡ New Plugin"), AI-ready prompts, validator CLI, community Browse tab, `.nspkg` import. | `ui/pages/plugin_wizard_mixin.py` |

---

## Settings

Not a nav section — reached from the header. Listed here because these options change app-wide behaviour.

| Setting | What it does | Key module |
|---|---|---|
| **Run at startup** | Registers NetSentinel to launch at sign-in. Picks its backend automatically: the WinRT `StartupTask` API on Store/MSIX builds (where the Run key is not the sanctioned surface), the HKCU Run key on winget/portable installs, and on Linux a file in `~/.config/autostart`, which every desktop reads. Not on a Mac. The checkbox reflects the state that actually resulted — if Windows policy or a user override blocks the change, it says so rather than silently reverting. | `modules/autostart.py`, `modules/startup_task.py`, `modules/autostart_linux.py`, `ui/pages/settings_cards.py` |
| **Start minimised to tray** | Launches straight to the tray icon with no window shown. Applies to every launch, not just automatic startup (`startup/start_minimised`; also available as the `--minimised` CLI flag). A Linux desktop without a tray, such as GNOME without an extension, gets the window in the taskbar instead. | `ui/pages/settings_cards.py`, `app.py` |
| **Probe Targets** | Settings → Monitoring. The destinations NetSentinel tests against: ping hosts (with a custom list, the first is used by the quick check and traceroute), TCP/TLS hosts on port 443 (also the offline banner's reference hosts once customised), the DNS lookup name, direct IPv4 resolvers, and the connection-check and logger HTTP URLs. **Advanced destinations** covers the IPv6 ping address and dual-stack host, extra HTTP checks, the quick download and load-test URLs, public-IP lookup URLs (plain IP response) and the DNS leak endpoint and zone; a blank download, load-test or leak URL turns that check off. What's Wrong?, the Health Check, the DNS benchmark, the Network Logger and availability monitoring share the profile, saved as `probe-settings.json` in the app data folder. It never changes Windows or router DNS. Save applies at once: checks you start and background monitoring use the new targets from their next run, the Hop-by-Hop Trace target follows unless you typed your own, and a running Network Logger offers **Restart logger**. An invalid entry is named with its field; the file stores only what differs from the defaults, and a damaged file shows an amber note on the card (defaults in use until the next Save). Explicit CLI `--targets` and named service tests still override it. `tools/diagnose-network.ps1` reads the same profile through `NetSentinel-cli probe-targets` and skips its DNS tests when the CLI is absent. The Windows service runs under its own account: to give it a profile, set `probe_settings_path` under `[logger]` in `%PROGRAMDATA%\NetSentinel\netsentinel-svc.ini` to the full path of a trusted `probe-settings.json` that account can read, leave `targets` blank, and restart the service. A missing or invalid file stops the service with an Event Log entry naming the setting. | `modules/probe_settings.py`, `ui/pages/settings_page.py` |
| **Theme** | Arctic Clean (light) and Midnight Pro (dark, default). Clicking a swatch restyles the whole running app immediately — no restart. | `ui/styles.py` |
