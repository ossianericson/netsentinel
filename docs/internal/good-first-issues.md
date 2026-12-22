# Good first issues: drafts, not posted

Written 2026-12-22 against `wip/not-released`. Each one was checked in the code on that day.
Post them after v2.9.0 is released, because the files on `main` differ until then. Three or four at
a time is enough: an issue that sits unanswered for weeks looks worse than no issue.

**Before posting:** label `good first issue` (exists), plus the label named in the draft. Add
"Comment here if you want to take it" and answer within a day or two; that decides whether a first
contributor stays. Numbers 7 and 8 add something new, so post them only if you want them.

| # | Title | Python needed | Hardware needed | Size |
|---|---|---|---|---|
| 1 | Glossary: explain NAT, CGNAT, UPnP, ICMP and WPS | no | no | 1 hour |
| 2 | Does it start on your Linux distribution? | no | a Linux PC | 1 hour |
| 3 | App Traffic: name six more well-known ports | a little | no | 1 hour |
| 4 | Garbled comments in `modules/rest_api.py` | no | no | 1 hour |
| 5 | WiFi verdict still counts your own mesh points as interference | some | no | an evening |
| 6 | IPv6 Devices: active sweep on macOS | some | a Mac | an evening |
| 7 | REST API: a `/metrics` endpoint for Prometheus | some | no | an evening |
| 8 | Hardware plugin for OPNsense or pfSense | some | the firewall | a weekend |

---

## 1. Glossary: explain NAT, CGNAT, UPnP, ICMP and WPS

Labels: `good first issue`, `documentation`

> NetSentinel explains technical words in tooltips and in the glossary. Five words that appear in the app have no entry yet: **NAT, CGNAT, UPnP, ICMP and WPS**.
>
> **What to do**
> - Add them to `data/glossary.json`. Every entry has a `term`, a one-sentence `definition` and a `detail` that says what to look for in the app. `ARP` is a good example to copy.
> - Add a row for each to the table in `docs/jargon-dictionary.md`.
> - The README says "35-term networking glossary": raise the number.
>
> Write for somebody who has never configured a router. No Python needed.
>
> **Done when** `python -m pytest tests/test_jargon_tooltip.py` passes.

## 2. Does it start on your Linux distribution?

Labels: `good first issue`, `documentation`, `help wanted`

> The setup notes cover Ubuntu/Debian and have one line for Fedora. We would like to know what is needed elsewhere (Arch, openSUSE, Mint, a Raspberry Pi, Wayland and X11).
>
> **What to do**
> - Run from source: `pip install -r requirements.txt`, then `python app.py`.
> - Click **Scan**, then open **WiFi Networks** and **Network Info**.
> - Write down the distribution, desktop, Python version, and every package you had to install.
>
> Comment here with the result, or add it to the Linux part of `docs/contributing.md` in a pull request. "It just worked" is a useful answer too.

## 3. App Traffic: name six more well-known ports

Labels: `good first issue`, `enhancement`

> **App Traffic** shows traffic on a port it does not know as "Other / Port 9100". These are common on home networks and missing from `_PORT_MAP` in `modules/app_traffic_classifier.py`:
>
> | Port | What it is |
> |---|---|
> | TCP 9100 | Printer (raw printing) |
> | TCP 631 | Printer (IPP) |
> | TCP 8009 | Google Cast |
> | TCP 8123 | Home Assistant |
> | TCP and UDP 22000 | Syncthing |
> | UDP 41641 | Tailscale |
>
> **What to do:** add them under a category that exists in `CATEGORY_ORDER` (printers need a decision: propose one in your pull request), and add each to the list in `tests/test_app_traffic_classifier.py`.
>
> **Done when** `python -m pytest tests/test_app_traffic_classifier.py` passes.

## 4. Garbled comments in `modules/rest_api.py`

Labels: `good first issue`

> The comment lines in `modules/rest_api.py` that should be a plain rule (`# ── Endpoints ──────`) read `â"€â"€ Endpoints â"€â"€…`, because the file was once saved with the wrong encoding. The list in the docstring at the top has the same problem (`--¢`).
>
> **What to do:** replace the garbled characters in comments and in the docstring. Nothing else: no code line changes.
>
> **Done when** the diff shows only comments and docstring, and `python -m pytest tests/test_rest_api.py` passes.

## 5. WiFi verdict still counts your own mesh points as interference

Labels: `good first issue`, `bug`

> With a TP-Link Deco connected under **Hardware**, the WiFi scan knows which networks are your own mesh points and removes their "co-channel interference" mark in the table. The sentence in the overall verdict is made earlier and is not updated, so it can still say "3 network(s) causing co-channel interference" when those are your own points.
>
> **Where**
> - `modules/wifi_scanner.py` builds `plain_verdict` and `co_channel_count` at the end of the scan.
> - `ui/scan_enrichment.py` clears `co_channel_conflict` afterwards ("Clear co-channel flags for BSSIDs whose OUI matches a known mesh unit").
> - `ui/monitor_state.py` shows `plain_verdict`.
>
> **What to do:** move the counting and the sentence into one function in `modules/wifi_scanner.py`, and call it again after the flags are cleared.
>
> **Done when** a new test, with one own mesh point and one real neighbour on the same channel, counts one network and not two.

## 6. IPv6 Devices: active sweep on macOS

Labels: `good first issue`, `help wanted`

> On Windows and Linux, **IPv6 Devices** pings the local network to wake quiet devices, then reads the neighbour table. On macOS only the second half happens: `ping_sweep_ipv6()` in `modules/utils_platform.py` lists the interfaces with `ip -6 addr show`, which macOS does not have, so it stops at "no link-local interfaces found, using cache only".
>
> **What to do**
> - On macOS, read the interfaces and their `fe80::` addresses from `ifconfig`.
> - Check the `ping6` options on macOS; the ones used for Linux differ.
> - Put the parsing in its own function, so that it can be tested with a saved `ifconfig` output.
>
> **Done when** the parser has a test, and you have seen more devices with the sweep than without it on a real Mac.

## 7. REST API: a `/metrics` endpoint for Prometheus

Labels: `good first issue`, `enhancement` · **A new feature: post it only if you want it**

> The read-only REST API gives JSON. People who run Prometheus and Grafana would like the same numbers as `/metrics` in the Prometheus text format.
>
> **What to do**
> - Add the route in `modules/rest_api.py`, behind the API key like the others (it is sent in the `X-API-Key` header).
> - Start small: number of known devices, open alerts, last speed test, last grade score.
> - Write the text format by hand; no new dependency.
> - Use the public `MetricStore` methods, no SQL in the route.
>
> **Done when** `tests/test_rest_api.py` covers the route with and without a key, and `docs/feature-reference.md` names it.

## 8. Hardware plugin for OPNsense or pfSense

Labels: `help wanted`, `enhancement` · **A new integration: post it only if you want it**

> Ten integrations ship with NetSentinel; a firewall is not among them. If you run OPNsense or pfSense, a plugin is one Python script with two functions, `get_info()` and `get_status()`.
>
> **Start here:** [the hardware plugin guide](https://github.com/ossianericson/netsentinel/blob/main/docs/hardware-plugins.md) and `plugins/template_plugin.py`. `plugins/mikrotik_plugin.py` is the closest example.
>
> Useful to show: WAN address and state, uptime, CPU and memory, connected clients. Read only, with a read-only API user.
>
> **Done when** the live test in the app passes on your firewall. Please name the version that you tested.

---

## Not in the list, on purpose

- **Webhook to Slack, Teams and Discord.** The app already says it is compatible, and it is not (see
  the audit, section 4e). A promise the app makes should be fixed by the project.
- **IPv6 traffic booked by the lower port.** It needs a design decision first.
