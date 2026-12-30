# Privacy Policy

**Last updated: 2026-12-29**

NetSentinel is a local desktop application. This document describes exactly what data the
application stores, where it stores it, and every connection it makes to the internet.

---

## TL;DR

- **Zero telemetry.** No analytics, no crash reporting, no usage statistics — ever.
- **No NetSentinel server and no account.** Nothing you scan is sent to the developer.
- **No AI features.** No data is sent to AI services.
- **Some connections happen without a click**: an update check and a speed-test server list
  at startup, internet checks and monitoring pings while the app runs, and vendor lookups for
  devices it cannot name. They are all listed below, with what they send, why, and how to turn
  them off. None of them goes to a NetSentinel server.
- **Device data leaves your PC in two ways only**: online MAC vendor lookups (on by default,
  can be turned off), and features you set up yourself (notifications, MQTT, the REST API's
  external access option and AbuseIPDB checks).

---

## What NetSentinel Stores Locally

Everything stays on your computer. The main store is one SQLite database, `NetSentinel.db`:

| Platform | Location |
|---|---|
| Windows | `%LOCALAPPDATA%\NetSentinel\` |
| macOS | `~/Library/Application Support/NetSentinel/` |
| Linux | `$XDG_CONFIG_HOME/NetSentinel/` (default `~/.config/NetSentinel/`) |
| Linux, as a snap | `~/snap/netsentinel/common/NetSentinel/` |

A portable copy that runs from a folder it can write to keeps `NetSentinel.db` next to the
program instead. Version 2.8.0 and older also did that when an installed copy was started as
administrator, and inside the macOS app. A database that is there already stays in use there.

| Data | Tables | Kept for |
|---|---|---|
| Devices: MAC, IP, hostname, vendor, type, your names and notes, IP history | `known_device`, `device_ip_history`, `device_annotations`, `device_classification_overrides` | Until you delete them |
| Device up/down state and events | `device_state`, `device_event` | 30 days |
| Device change history (appeared, disappeared, type changed) | `device_events` | 365 days |
| Alerts | `alert_fired` | 365 days |
| Latency samples | `rtt_sample` | 30 days, then summarised per day in `daily_rollup` (kept) |
| Speed tests, including your public (WAN) IP and, with a 5G modem, its cell and radio data | `speed_test` | Until you delete them |
| Network grade results | `grade_result` | Until you delete them |
| Per-application traffic samples (App Traffic) | `app_traffic_sample` | 35 days |
| Certificate, service and Home Assistant checks | `cert_check`, `service_check`, `ha_detected` | 30 days |
| Modem and mesh router signal readings | `modem_signal_log`, `mesh_signal_log` | 30 days |
| Hardware plugin log | `plugin_log` | 30 days |
| CVE tracking, configuration snapshots, topology snapshots, network segment names | `cve_lifecycle`, `config_snapshot`, `topology_snapshots`, `network_segments` | Until you delete them |

Old rows are removed once a day while the app runs.

Other files and stores on your computer:

- **Settings**: the Windows registry (`HKEY_CURRENT_USER\Software\NetSentinel`), or
  `NetSentinel.ini`, plus `probe-settings.json` (your Probe Targets) in the folder above.
- **Passwords and API keys**: the operating system's credential store (Windows Credential
  Manager, macOS Keychain, Linux Secret Service). Never in a settings file. As a snap it may not open the key
  ring: it encrypts a file of its own with a secret that the desktop keeps for it.
- **Logs**: `netsentinel_app.log`, `netsentinel_crash.log`, `netsentinel_exceptions.log` and
  similar in the folder above. They stay on your PC; NetSentinel never uploads them.
- **Network Logger CSV files and saved reports**: `Documents\NetSentinel\` (and
  `~/NetSentinel-Reports` for scheduled reports).
- **Caches**: threat-intelligence feeds, the speed-test server list, the GeoLite2 location
  database, in the folder above.
- **Windows service** (optional): its configuration and logs in `%PROGRAMDATA%\NetSentinel\`.

NetSentinel does **not** write captured packets to disk. Packets are analysed in memory and
discarded.

---

## Connections NetSentinel Makes

### Without a click

| When | Destination | What it sends | Why | How to turn it off |
|---|---|---|---|---|
| Every startup | `api.github.com` | A request for the latest release (your IP address is visible to GitHub, as with any web request) | Tells you when an update is available | Always on |
| Every startup, and when you open Speed Test if the list is over 30 minutes old | `www.speedtest.net` and the nearest Ookla test servers | A request for the server list, then short latency probes | Picks the fastest test server | Always on |
| Same time, only if speedtest.net does not give a location | `ip-api.com` (plain HTTP) | A request that returns your approximate location from your IP address | Picks a nearby test server | As above |
| Every 30 seconds | `1.1.1.1` and `8.8.8.8` on TCP port 443 (or the TCP hosts in your Probe Targets, if you changed them) | A connection attempt, no data | Shows the "no internet" banner | Always on: it sends no data, and the banner depends on it |
| Every 60 seconds (availability monitor) | Your Probe Targets — by default `8.8.8.8` and `1.1.1.1` | Ping | Availability, latency and outage history, and the Internet Down alert | Change the targets under Settings → Monitoring → Probe Targets |
| Every 60 seconds by default, while the Network Logger runs (it starts automatically) | Your Probe Targets — by default `8.8.8.8`, `1.1.1.1`, `google.com` — and a lookup of `www.google.com` through your normal DNS resolver | Ping and one DNS lookup | The Network Logger's CSV history | Untick "Auto-start on launch" on the Network Logger page, or stop it there |
| Only when every monitoring target fails | `www.msftconnecttest.com` (plain HTTP), and a lookup of `www.google.com` | A connectivity check request | Tells a blocked target from a real outage | As for the availability monitor |
| At startup, and after each device scan, for devices the offline vendor database does not recognise | `api.macvendors.com` | The device's full MAC address | Names the device's manufacturer | Untick "Allow online MAC vendor lookups" under Settings → Monitoring → Network Scanning |

The Network Logger's optional HTTP and TCP checks (off by default) add
`connectivitycheck.gstatic.com` and TCP connections to `www.speedtest.net`, `www.cloudflare.com`
and `www.google.com` on each cycle.

### When you run a feature

| Feature | Destination | What it sends |
|---|---|---|
| Speed Test (on demand, or on a schedule you set) | Ookla speed-test servers | Test traffic. The Ookla CLI is run with its licence and GDPR terms accepted on your behalf; Ookla's [privacy policy](https://www.ookla.com/privacy) applies |
| Health Check, What's Wrong?, Exposed to Internet | `api.ipify.org`, `icanhazip.com`, `ifconfig.me`, `ipinfo.io` | A request that returns your public IP |
| Health Check, What's Wrong?, Probe Targets → Check | `www.msftconnecttest.com`, `connectivitycheck.gstatic.com`, `captive.apple.com`, `1.1.1.1`; TCP connections to `www.speedtest.net`, `www.cloudflare.com`, `www.google.com` | Connectivity and captive-portal check requests |
| Diagnostics download and load tests | `speed.cloudflare.com` | Download traffic |
| DNS leak test | `bash.ws` | About ten DNS lookups through your normal resolver; the service sees your public IP and your resolvers' IPs |
| DNS benchmark | The resolvers in your Probe Targets (by default Cloudflare, Google, Quad9) | DNS queries |
| Service Diagnostics | The services you test (Netflix, Steam, PlayStation Network and others, or any host you type) | DNS, TCP and HTTPS probes |
| CVE Lookup | `services.nvd.nist.gov` | The product name and version from a device's service banner. No IP or MAC addresses |
| Threat Intel → Update Feeds | `feodotracker.abuse.ch`, `rules.emergingthreats.net`, `netapi.com` | Nothing; downloads blocklists |
| Geolocation Map → Quick Download | `raw.githubusercontent.com` (P3TERX GeoLite2 mirror) or MaxMind | Nothing; downloads the location database |
| Hardware → browse plugins | `raw.githubusercontent.com` | Nothing; downloads the plugin index |
| Home Automation → look up a device's vendor online | `api.macvendors.com` | That device's full MAC address. This button asks online even when automatic online lookups are turned off |
| Cloud Metadata probe | `169.254.169.254` and `metadata.google.internal` | Requests that only answer from inside a cloud virtual machine |
| Port Scan, Traceroute, Login Test | The hosts you choose | The probes the tool describes |

### Only if you turn it on

| Feature | Destination | What it sends |
|---|---|---|
| Scheduled Posture Scans (off by default; Security Overview) | `services.nvd.nist.gov` twice a day; a public-IP lookup once a week | The same as CVE Lookup and Exposed to Internet above |
| AbuseIPDB check (needs your API key and a consent tick) | `api.abuseipdb.com` | One public IP address and your API key |
| Notifications: webhook (e.g. Slack, `hooks.slack.com`, Discord, `discord.com`, or Microsoft Teams), Telegram (`api.telegram.org`), Pushover (`api.pushover.net`), ntfy (`ntfy.sh` or your own server), email | The service you configure | Alert text, which names devices and their IP addresses. If you press Email me this report: the weekly report, which also lists hardware addresses and uptime |
| MQTT / Home Assistant | Your MQTT broker | Each device's MAC, IP, hostname and vendor. Port 1883 is unencrypted unless your broker uses TLS |
| REST API | Listens on `127.0.0.1:8765`; with "Allow external access", on every network interface | Your device, alert and uptime data to whoever can reach it (plain HTTP, API key required) |
| Hardware plugins (router, mesh, modem, NAS) | The device on your network you register | The credentials you enter for that device |

### Listening for messages

NetSentinel listens for syslog messages (UDP 514, or 5140 without administrator rights) and
SNMP traps (UDP 162) on all network interfaces, so routers and switches on your network can
send it their logs. It only receives; nothing is sent back.

### What NetSentinel never does

- No analytics, usage statistics, or crash reports are sent anywhere (Sentry, Datadog,
  Mixpanel, Amplitude or anything else).
- No data is sent to a NetSentinel server. There isn't one.
- No data is sent to AI or machine-learning services.

You can check all of this by reading the source code or by watching the app with a network
monitor.

---

## Third-Party Services

| Service | Used for | Their privacy policy |
|---|---|---|
| GitHub | Update check, GeoLite2 mirror, plugin index | [GitHub privacy](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement) |
| Ookla (Speedtest) | Speed tests and server list | [Ookla privacy](https://www.ookla.com/privacy) |
| ip-api.com | Approximate location for choosing a speed-test server (fallback only) | [ip-api.com legal](https://ip-api.com/docs/legal) |
| abuse.ch (Feodo Tracker) | Threat blocklist | [abuse.ch privacy](https://abuse.ch/privacy-policy/) |
| Proofpoint (Emerging Threats) | Threat blocklist | [Proofpoint privacy](https://www.proofpoint.com/us/privacy-policy) |
| NetAPI (Nightwatch honeypot list) | Threat blocklist (CC BY 4.0) | [netapi.com](https://netapi.com/compromised-ips/) |
| AbuseIPDB | IP reputation check (opt-in) | [AbuseIPDB privacy](https://www.abuseipdb.com/privacy-policy) |
| MAC Vendors | MAC vendor lookup | [macvendors.com](https://macvendors.com/) |
| NIST NVD | CVE lookup | [NIST privacy](https://www.nist.gov/privacy-policy) |
| Cloudflare | Diagnostics download test, default ping and DNS target | [Cloudflare privacy](https://www.cloudflare.com/privacypolicy/) |
| bash.ws | DNS leak test | [bash.ws](https://bash.ws/) |
| ipify, icanhazip, ifconfig.me, ipinfo.io | Public IP lookup | Each service's own site |
| Google, Microsoft, Apple | Connectivity checks and the default ping and DNS targets | Each company's own privacy policy |

---

## Your Rights

Because NetSentinel stores all data on your computer, you have full control:

- **View**: open `NetSentinel.db` with any SQLite browser.
- **Export**: use the export buttons in the app.
- **Delete**: close NetSentinel and delete the NetSentinel folder listed above (and
  `Documents\NetSentinel\` for logs and reports).

There is no account, no cloud copy, and no third party to contact for deletion — your data is
only on your machine.

---

## Contact

Privacy questions: open an issue at [github.com/ossianericson/netsentinel](https://github.com/ossianericson/netsentinel/issues)

Security issues: see [SECURITY.md](https://github.com/ossianericson/netsentinel/blob/main/SECURITY.md)
