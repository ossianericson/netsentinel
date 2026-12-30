# Spike — Linux: a small helper gets the network right, the window never runs as root

**Status:** approved on 2026-12-28 and built. The `.deb` and the AppImage (section 15) and the snap (section 16) turn it on; from
source the switch `experimental/net_helper` is off. Sections 1 to 3 are as they were on the day of the trials (code `053dd43`
and the released v2.9.4); the rest describes what is in the code.
**Result of the trials:** works, in two test versions, also on a stock Ubuntu 24.04 kernel with systemd,
polkit and AppArmor. Not tried then: a real snap, Debian, Wi-Fi, the desktop's password window (section 13).
**Related:** RULE-SPIKE1, RULE-REQ1, RULE-REQ2, RULE-EXP1, RULE-SURF1, RULE-UX8, RULE-WIN28, RULE-ID4,
`one-folder-build.md`.
**Trigger:** scapy (GPL-2.0-only) and PyQt6 (GPL-3.0-only) may not be one program, and Linux users have to
start the whole window with `sudo`.

## 1. Four decisions

| # | Question | Recommended |
|---|---|---|
| 1 | What is inside the helper: scapy, or our own packet code? | **Own code.** Same answers in every trial, a quarter of the memory, counts fast traffic correctly, no GPL-2.0 part in the Linux build. scapy stays in the test suite as the referee (section 3) |
| 2 | `.deb`: may an administrator's account (group `sudo`) use the helper without a password? | **Yes.** It can do little harm (section 7), and the background watches work after login. The alternative is a password at every start of the app |
| 3 | Network Map closes the whole app: with the v2.9.4 download on an updated Ubuntu 24.04 or 26.04 for **normal users too**, and for root on every system. Repair both before the helper, each as a small change of its own? | **Yes.** The first is the most urgent thing in this document (section 2) |
| 4 | The new vendor list: on Linux first, or on Windows too? | **Linux first.** On Windows 2% of the maker names would change |

**Decided by Ossian on 2026-12-28:** all four as recommended, and the licence conflict is to go from the Windows, Mac and
Store versions too. So the packet code serves every system, and with scapy gone the new vendor list does too: on Windows
2% of the maker names change.

## 2. Why: what fails today (RULE-REQ2)

scapy opens its raw sockets inside the window's own process, so the window needs the right. `is_admin()` in
`modules/utils.py` only asks for uid 0, and the app says "Start NetSentinel with administrator (root)
rights". Who follows that gets this on Network Map:

| Started as | Network Map |
|---|---|
| **v2.9.4 as downloaded**, updated Ubuntu 24.04, normal user or `sudo` | **the whole app ends at once**, exit code 134: "Could not initialize GLX" |
| From source, normal user | works. On a stock Ubuntu 24.04 Chromium's outer sandbox is off, because Ubuntu gives user namespaces only to programs it knows. The inner one (seccomp) is on |
| From source, `sudo` | **the whole app ends at once**, exit code 1, nothing in the crash log. Chromium: "Running as root without --no-sandbox is not supported" |
| `sudo`, Classic view saved | the same: `showEvent()` starts the web view in any case |
| `sudo`, `QTWEBENGINE_DISABLE_SANDBOX=1` | works, but as a browser engine without a sandbox, as root |
| `sudo`, web view not started | works, Classic view |

Seen with a click in the real main window and with `--smoke-maps`. There are two faults:

**A. The download, on every updated Ubuntu after 22.04, for normal users too.** The program is built on Ubuntu 22.04 and
carries that version's `libstdc++.so.6`. Inside the program it takes the place of the system's own, but the graphics
driver needs a newer one: "version `GLIBCXX_3.4.32' not found (required by /lib/x86_64-linux-gnu/libLLVM.so.20.1)".
- The driver is Mesa: Intel, AMD and virtual machines. NVIDIA's own driver could not be tried.
- Same result in this workspace, in X11 and in Wayland, and on a clean Ubuntu 24.04.5 in a virtual machine.
- With the system's own file in front, the same download draws the map. This helps users today:
  `LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libstdc++.so.6 ./NetSentinel`
- Other versions, asked of each one's own loader with its own graphics driver and our file in front: 25.10 and 26.04 with
  updates fail in the same way. 22.04 loads, and so do 24.04 and 26.04 as first released. Systems built on 24.04, such
  as Linux Mint 22, get the same driver packages, so probably they are hit too.
- **Repair:** `NetSentinel.spec` leaves this one file out on Linux. Then the driver loads on all of them. The program itself
  asks for `GLIBCXX_3.4.29` at most, and Ubuntu 22.04, the oldest Ubuntu it can start on, has 3.4.30.
- **Why no check saw it:** the release only runs `--smoke`. The branch check does run `--smoke-maps`, but on Ubuntu
  22.04, where the program was built. On 24.04 the same check fails, so it must run there too.

**B. Root, on every system.** Chromium refuses to run as root. No setting repairs this well: a window with 69 pages,
plugins and a web engine must not be root. **Repair:** as root the web view is not started, Classic is shown, and one
sentence says why.

## 3. What was tried

| Question | Result |
|---|---|
| Which right do the features need? | Only `cap_net_raw`. Twelve scapy features gave the same results for user `nobody` with this one right as for root |
| File capability on a PyInstaller program | Breaks: the loader then ignores `LD_LIBRARY_PATH`. On a system without the build PC's libraries: `libexpat.so.1: cannot open shared object file`, exit 255. On the build PC it works, so a test there proves nothing |
| The right handed over at the start (systemd), or root that gives up all the rest | Works, one file and folder |
| `pkexec` and an AppImage | Root cannot look into a mounted AppImage ("Permission denied"). `pkexec` can start the AppImage file itself, and the helper answers over stdin and stdout |
| `pkexec` in general | Drops `LD_PRELOAD`, `PYTHONPATH` and the rest. With no password window on the desktop: exit 127 |
| Who is calling? | The kernel says it: account and groups (`SO_PEERCRED`, `SO_PEERGROUPS`), and with AppArmor the name of the program's profile |
| A second program in the app's folder | PyInstaller builds it; costs 1.3 MB |

**scapy or own code.** Both test versions speak the same language (section 6) and gave the same answers to
fourteen questions in a simulated home: devices, TCP and UDP ports, a firewall's refusal, the OS probe, ARP, STP,
LLDP, DNS, DHCP offers, traffic over IPv4 and IPv6. Cut-off and nonsense frames ended neither of them.

| Built program | Own code | scapy 2.8 |
|---|---|---|
| Lines for the packet part (test version) | 238 | 92 |
| Size | 1.3 MB in the app's folder | 22 MB in a folder of its own |
| Ready to answer | 0.03 s | 0.26 s |
| Memory, idle / after 65,535 ports | 15 / 27 MB | 56 / 311 MB |
| 65,535 ports at "5,000 a second" | 13 s | 55 s |
| Traffic counted at 10,000 / 40,000 / 80,000 frames a second | 100 / 100 / 100% | 67 / 17 / 8% |
| Also needed | nothing | libpcap |

The price of own code: we own about 240 lines that read bytes from the network. The six capture filters are
fixed byte code from `tcpdump -ddd`. The tests feed the same recorded frames to scapy and to our code and
compare, so scapy goes on checking it without being shipped.

## 4. The design

```
NetSentinel                               netsentinel-net
your account                    JSON      an account that owns nothing
window, web view, plugins,   <-------->   cap_net_raw and nothing else
database; no root                         no files, no programs, no internet
```

The helper sends three fixed kinds of question and listens. It answers with facts from packet headers, the names in
DNS questions and whole STP and LLDP frames, never with what people send. It knows no devices, alerts or verdicts:
these stay in `modules/`, the same on every system.

## 5. What needs the helper, and what does not

| Page | Asks the helper for | Without the helper |
|---|---|---|
| Devices | nothing | as today |
| Port Scan (UDP) | nothing | complete: ordinary UDP sockets, the kernel reports a refusal |
| Full Device Discovery, Config Snapshots | `arp_sweep` | complete up to 1,022 addresses (/22): the kernel asks, the app reads its table. In a larger network the page says that only a part was searched |
| Port Scan (TCP) | `tcp_syn` | ordinary connections: the same open, closed, filtered. The device sees a connection, and the page says so |
| OS Detection | `tcp_syn` with the fixed probe | ping and service banner, as today |
| DHCP Rogue Monitor and its watch | `dhcp_discover` | not possible, the page says why |
| Rogue Bridge (STP), LLDP on Network Map | `listen`: stp, lldp | not possible |
| ARP Spoof Watch and its watch | `listen`: arp | not possible |
| Broadcast Storm, Bandwidth Usage, Traffic Overlay | `listen`: frames | not possible |
| App Traffic, IoT Behaviour | `listen`: flows | not possible |
| Protocol Visualizer, Live Mode | `listen`: arp, dns | not possible |
| 802.11 Monitor | not in version 1 (section 14) | not possible |
| Every ping, in the snap only | `ping` | how long an ordinary connection takes |

The kernel's own table holds 1,024 addresses: in a trial with 3,000 living devices the way without rights
found 1,017, the helper all of them. In a home network (/24) both found every device in 2 seconds.

## 6. The language (protocol 1)

One JSON object per line, UTF-8. The helper speaks first:

```json
{"helper":"NetSentinel","protocol":1,"ops":["arp_sweep","dhcp_discover","listen","ping","tcp_syn"],"interfaces":["eth0"],"listens":true}
```

`listens` is false when the helper was started without the right, as in a snap whose plug is not connected.

Question, answers, end:

```json
{"id":7,"op":"listen","args":{"what":"arp","iface":"eth0","seconds":20}}
{"id":7,"ev":"data","facts":[[2,"02:00:00:00:00:01","192.168.1.1","192.168.1.20","02:00:00:00:00:01"]],"missed":0,"seconds":0.0}
{"id":7,"ev":"done","result":{"frames":812}}
```

- `{"id":7,"op":"cancel"}` ends a job early. It still answers `done`, with what it has.
- `{"id":7,"ev":"error","code":"no_permission"}`. Codes: `bad_request`, `not_allowed`, `no_permission`,
  `network`, `busy`, `internal`. Never a sentence for people: the window words it (RULE-A2).
- `seconds` comes with counters (`frames`, `flows`): how long they were counted, so that bytes become a rate.
- `missed` counts what was lost, in the kernel (`PACKET_STATISTICS`) or by a limit. More than 0 means the
  page calls its result incomplete (RULE-SURF1).
- `protocol` goes up when an old window would misread a new helper. If they differ, the window says
  "NetSentinel was updated while it was open. Use ⚙ › Quit, then start it again."

| Op | Arguments | Answer |
|---|---|---|
| `arp_sweep` | `net`, `iface`, `timeout_s` | `devices`: address and MAC |
| `tcp_syn` | `hosts`, `ports`, `pps`, `timeout_s`, `os_probe` | per answer: TCP flags, and with `os_probe` window, TTL, DF, option names; ports refused by ICMP; how many were asked |
| `dhcp_discover` | `iface`, `seconds` | each DHCP packet: sender, offered address, options by number |
| `ping` | `host`, `count`, `timeout_s`, `size`, `whole` | per answer: its number, milliseconds, TTL. `whole`: a router may not cut the packet |
| `listen` | `what`, `iface`, `seconds` | arp: kind, MAC, address, asked address, sender · stp, lldp: sender and the frame · dns: sender, receiver, question or answer, name · frames, once a second: count and bytes per sender and receiver · flows, once a second: count, bytes and new connections per pair of addresses and ports |

It is documented and simple on purpose, so that any program could use it (section 10).

## 7. Input checks

**The caller picks the target, the ports and the pace. It never picks the sender, the contents, a file or a
program.** Everything is checked before the first packet leaves:

- An unknown op, an unknown argument (such as `source`) or a wrong type: refused.
- `iface`: one of the kernel's own list, up, Ethernet or Wi-Fi. `net`: directly attached to it, /20 or smaller.
- `hosts`: 1 to 256 IPv4 addresses, no multicast, broadcast, loopback or reserved ones. `ports`: text like
  `22,80,8000-8100`, 1 to 65535.
- `ping`: one address, IPv4 or IPv6, no multicast, broadcast or loopback; only `ff02::1` with an adapter, which is every IPv6
  device on that cable. 1 to 100 of them, one a second, up to 65,000 bytes.
- `pps`: 0.05 to 5,000; the page offers 10 to 5,000. The first test version broke its own limit when answers came fast (65,535
  ports in 0.6 s), so the pace has a test of its own.
- 16 KB a line, 40 jobs per connection, 4 connections per account, 200 facts per message, 4,096 counters, one
  DHCP question in 5 seconds. A listener ends with its connection.

**What a hostile program in an allowed account could do:** see which addresses this computer talks to and which
names are looked up, count traffic, scan ports with this computer's true address, ask for DHCP offers.
**What it could not do:** read what people send, forge a sender, send packets of its own, read files, start programs,
change a setting, become root. A member of Debian's `wireshark` group can record everything.

The helper logs who connected and whom it refused, never what it saw.

## 8. Who may call, and how the helper gets its right

First thing in every case, before a byte is read: an account that owns nothing, only `cap_net_raw` left, no way to get
more (`no_new_privs`, empty bounding set), no cache or settings folder of any user.

| | `.deb` | snap | AppImage, from source |
|---|---|---|---|
| Runs as | systemd service with an account that exists only while it runs (`DynamicUser`) | root service inside the snap's sandbox; gives up all but `cap_net_raw`, changes to `_daemon_` | child of `pkexec`; gives up all but `cap_net_raw`, changes to `nobody` |
| The right comes from | `AmbientCapabilities=CAP_NET_RAW` | plug `network-control`, on the service only. `network-observe` allows no capture sockets | the desktop's password window |
| Channel | `/run/netsentinel/net.sock` | `$SNAP_COMMON/net.sock` | stdin and stdout, which nobody else can reach |
| Starts and ends | when the window asks; 60 s after the last caller | the same | first click on "Allow listening"; with the window |
| Who may call | root, or groups `sudo`, `admin`, `wheel`, `netsentinel` | the same, and where AppArmor is on, only the snap's own window | who knows an administrator's password |
| The user must | nothing | once: `sudo snap connect netsentinel:network-control` | type the password once per start of the app |

**Tried as a real systemd service:** the desktop user was served, a user outside the groups was refused, it
ended when idle, came back after `kill -9`, served eight callers at once and cut off a flood of rubbish.
`systemd-analyze security` rates it 1.7 ("OK").

**`.deb`:** the package enables the socket, not the service. An update stops the service, and the next question starts
the new one. Removing the package takes both away. Without systemd the window uses `pkexec`, as the AppImage does.

**Ways not taken**
- *File capability:* breaks PyInstaller (section 3), and gives a raw socket to everybody who may start it.
- *A small C starter that hands the right on:* works, but its caller controls how it starts; a second language
  to build, and a group with a new login, as for Wireshark.
- *A broker that hands out open raw sockets:* the receiver can read and forge everything, so checks are useless.
- *`pkexec` in the `.deb`:* a password at every start, and no background watch can start by itself.

**The AppImage's weak point:** the file lies in the user's own folder. A hostile program there could change it
before the password is typed. That was so for `sudo ./NetSentinel` too; the `.deb` and the snap do not have it.
The part of the AppImage that mounts it also stays root beside the helper, for as long as that runs. It serves the
file to it and listens to nobody.

## 9. In the app

- **Switch:** `experimental/net_helper` (RULE-EXP1): on in the packages, which bring the helper, and off from source;
  `NETSENTINEL_NET_HELPER=1` for tests. Linux only: on Windows and macOS it is never asked. Off, the pages that listen
  need `sudo` as before.
- **One way of reading a packet on every system.** `modules/capture.py` hands each module facts, and the module judges
  them. It no longer matters to the module who read the frame.
- **`Capture`** behaves like scapy's `AsyncSniffer` (`start`, `stop`, `thread`, `exception`, `running`), so
  `capture_failure()` stays unchanged. New: `missed`, and `counted_s` for rates.
- **States:** `ready`, `starting`, `ask_password`, `connect_snap`, `join_group`, `outdated`, `missing`. Each has one sentence
  and one button or command. They replace "Npcap" and "root" in the Linux texts.
- **No password window unasked (RULE-UX8).** Much listening starts by itself: Rogue Bridge and Broadcast Storm in
  every Scan, LLDP after it, the Traffic Overlay when Network Map opens, What's Wrong?, two watches. On an
  AppImage these say "Not checked" with the button "Allow listening". With the `.deb` and the connected snap they just run.
- **Who used `sudo` until now** has the settings in `/root/.config/NetSentinel`, and a history beside the downloaded
  program that belongs to root. A normal start cannot write to that file and begins with an empty one. A package that is
  started as root says that it needs no `sudo` any more, and its link leads to the commands that hand both over (README).
- **A slow start.** Just after login on a slow PC systemd needs seconds to start the helper. The window hears `starting`
  at once; a check, on its own thread, waits for up to 30 seconds.

## 10. Licences

Not legal advice. From the packages' own metadata: scapy 2.8.0 is GPL-2.0-only, PyQt6 and PyQt6-WebEngine 6.11.0
are GPL-3.0-only, `tplinkrouterc6u` is GPL-3.0-or-later.

- The FSF calls programs that talk through pipes or sockets normally separate, unless they exchange complex
  internal data structures. Hence a documented language with plain facts, and no shared objects.
  (Rogue Bridge and Broadcast Storm run in a process of their own today, but as the same program with pickled objects.)
- **The helper is MIT like the rest,** and may share the app's folder.
- **The same conflict is in the Windows, Mac and Store versions up to v2.9.4.** From v2.9.5 no build holds scapy:
  `NetSentinel.spec` leaves it out, and `test_spec_hiddenimports.py` fails when anything of the app asks for it.
- **A built program as a whole** is passed on under version 3 of the GPL, because PyQt6 is in it. The source is public, and
  the licence texts of PyQt6 and Qt are in the program since v2.9.5. The README says so.

## 11. What replaces scapy's vendor list

scapy carries Wireshark's list. The app asks by the first three bytes, so 35,127 of its 50,825 entries count; the
small makers' ranges are never found. The replacement is a table made from IEEE's own public list. Debian ships
that list and notes that IEEE claims no copyright in it and does not limit its distribution.

| Compared with IEEE's list of 25 December 2026 | scapy 2.8 | New table |
|---|---|---|
| Ranges of three bytes | 35,127 | 40,787 |
| Smaller ranges that are looked up | 0 | 14,132 |
| Same name on screen, where both know the range | | 98.0%; most others are renamed firms (ARRIS, now CommScope) |

- `data/ieee_oui.tsv.gz`, 545 KB, loaded at the first lookup (0.2 s, 9 MB). `modules/oui_table.py` looks for the
  longest range first.
- `tools/build_oui_table.py` makes it, by hand before a release. Neither the build nor the app downloads it. It
  checks the list before it replaces the old table (RULE-FEED1), writes names that are ALL CAPITALS normally, and
  leaves out "Private" and "IEEE Registration Authority" (448 blocks that are split among small makers).
- Used in step 3 of `modules/mac_lookup.py` and in `mac_registry._validate_against_ieee()`, so that a scan and the
  repair pass keep asking the same source (RULE-ID4).
- Fewer addresses go to api.macvendors.com. The command-line program, which has no scapy, gets a vendor list.

## 12. What was built (step 2)

| Where | What |
|---|---|
| `nethelper/` | The packet code and the helper: bytes of a frame (`frames.py`), the kernel's sockets and Npcap or libpcap (`link_linux.py`, `link_pcap.py`), questions and listeners (`probes.py`, `listeners.py`), the checks of section 7 (`ops.py`), the language (`session.py`), rights and callers (`rights.py`, `service.py`), the kernel's tables (`netlink.py`), Wi-Fi management frames (`radio.py`). It imports nothing of the app |
| `modules/capture.py` | The one door for every module: `Capture(what, on_fact)` listens, `ask(op, ...)` sends. It decides who does the work: this process, the helper, or ordinary connections |
| `modules/net_helper.py` | The window's side of the helper: switch, states, the talk |
| `modules/plain_probes.py` | Devices, TCP and UDP ports with ordinary sockets |
| `modules/linux_net.py` | Own addresses, router and neighbours from the kernel; `ip` and `arp` only where a sandbox forbids the question |
| `workers/net_helper_worker.py`, `ui/npcap_banner.py` | "Allow listening" and Linux's own words |

**Changed on the way**
- The packet code is not for Linux only. Windows and macOS use the same `nethelper/` through Npcap and libpcap, so scapy left
  every build (decision of 2026-12-28), and with it the reason to keep two ways of reading a packet in each module.
- A Linux account without any right asks with ordinary connections. Section 5 planned that; it now holds for root too when
  the address is this PC's own, and on Windows behind a VPN that lets only connections through.
- Rogue Bridge and Broadcast Storm run in a thread on Linux. A process of its own could not reach the helper.
- The LLDP scanner only listens. It used to send an announcement of its own on Windows.
- Facts come while a job runs. `done` has only what is left to say.

**Tests:** `test_nethelper_*.py` (frames against scapy, checks, session, rights, listeners, and `_real`: a small network of
kernel namespaces, once through the kernel's sockets, once through libpcap), `test_capture.py`, `test_net_helper.py`,
`test_plain_probes.py`, `test_oui_table.py`, `test_npcap_banner.py`, `test_net_helper_worker.py`, `test_spec_hiddenimports.py` (no
build holds scapy).

**Done when (RULE-REQ1), and where it stands on 2026-12-28**

| | Goal | State |
|---|---|---|
| 1 | A normal user gets the same result as root with scapy | Yes, in the lab of namespaces, against scapy's own reading of the same frames |
| 2 | The window has no right, and nothing of scapy is in it | Yes |
| 3 | The helper: not uid 0, only `cap_net_raw`, `NoNewPrivs` 1, before it reads the first byte | Yes, from source and out of the built file, on a stock Ubuntu 24.04 after a typed password |
| 4 | Every check of section 7 has a test with the bad value; random lines do no harm | Yes |
| 5 | The pace holds; at 40,000 frames a second nothing is lost, or `missed` says how much | Yes: 10,000 ports in 2.0 s at 5,000 a second, no frame lost |
| 6 | The helper killed while a page listens: the page says that it could not check | Yes: each module with a capture that dies, and Bandwidth Usage in the real window |
| 7 | The window gone: the helper has ended within a second | Yes |
| 8 | No password window without a click | Yes; one that is open closes with the app |
| 9 | Windows works as before | The suite gives the same results as v2.9.4's code when it is told to be on Windows and what only Linux has is taken away. The branch check on Windows found one fault, repaired: a wait for no connection at all is an error there (`plain_probes.py`). Installer, service and Store package passed. **Open: a real PC with Npcap** |
| 10 | What was built draws both maps on updated Ubuntu 22.04, 24.04 and 26.04 | 24.04 and 26.04 yes. **Open: 22.04, which the branch check tries** (its first run stopped before that, section 15) |

## 13. What could not be tried, and what needs a real PC

**Not possible in the workspace:** Debian (its mirror is not reachable), a whole system of another Ubuntu than 24.04, the
Snap Store with its base and graphics snaps (section 16 says what stood in for them), arm64. GitHub's machines can run
all but the last, but only after a push.

**The real PC answers for itself:** `python tools/packet_check.py`, as administrator or with `sudo`, asks each question once
and compares the answer with the system's own tables and counters, ordinary connections, a ping and scapy. It prints no
address. In the lab all of it agrees on both ways to an adapter.

**Needs a real Linux PC:** the password window of GNOME and KDE · Wi-Fi adapters · a managed switch (STP, LLDP) and
a second DHCP server · Network Map with real graphics cards, NVIDIA too (here everything was drawn in software) ·
traffic counting during a real speed test · suspend, cable out, change of network while it listens.

**The packages** (step 4) have their own list in section 15, **the snap** (step 5) in section 16.

## 14. Found on the way

1. **Bandwidth Usage and App Traffic showed too little on a fast connection.** With v2.9.4's code on Linux: 115 Mbit/s of
   traffic showed as 76 and 62, 461 Mbit/s as 75 and 62. scapy cannot read faster, and nothing said so. Not measured
   on Windows; the code was the same. *Now counted right in the lab, and what a PC cannot count is said.*
2. **802.11 Monitor on Linux said "Starting monitor mode…" and nothing ever followed.** *The page says now that it is
   not available on Linux.*
3. `mac_registry` called `8c:c8:f4` Samsung. IEEE has split that range among small makers. *Corrected.*
4. `is_npcap_available()` knew libpcap only at its x86_64 places. *Linux needs no libpcap any more.* On a Mac it looked for a
   file, and since macOS 11 the system's libraries are no files. *It asks the system now; not tried on a Mac.*
5. **LLDP on Network Map never starts, on any system.** `_start_lldp_discovery()` in `ui/scan_wiring.py` returns when
   `net_info` has no "interface", and it never has one. *Open: the scanner would work without it.*

## 15. The packages (step 4)

`NetSentinel.spec` makes a folder: `NetSentinel`, the helper `netsentinel-net` (1.4 MB, without Qt) and their libraries.
`packaging/linux/build_packages.py` makes both packages from it, on Ubuntu 22.04. Tried with it on 2026-12-29:

| | `.deb` (164 MB) | AppImage (188 MB) |
|---|---|---|
| For | Ubuntu 22.04, Debian 12 and newer (glibc 2.35) | every other 64-bit Linux with glibc 2.35 |
| Install | `apt` brings what is missing; menu entry, icons, store data | nothing. It needs `fusermount` (package `fuse3`), which desktops have; without it, it ends with a message that only a terminal shows |
| Listens | the socket is there at once, for administrators | after a password, with a click |
| Network Map on Ubuntu 24.04 | Chromium's own namespaces (user, processes, network) and seccomp, through an AppArmor profile | seccomp only: AppArmor cannot know a file in Downloads |
| History and settings | `~/.config/NetSentinel` | the same, or beside the file when an older download kept them there |
| Removed with everything | nothing left but what each user has recorded | delete the file |

**Which libraries come along** (`libraries.py`). A program loads each library once, so ours, two years old, is also the one
that the graphics driver and the fonts of the system get. That was fault A of section 2. Left to the system: what the
AppImage project lists, what GLib, D-Bus and the drivers use besides, and all of GTK and CUPS, which two plug-ins of Qt had
brought. Compared with 485 system libraries of Ubuntu 24.04 and 490 of 26.04: no driver, font or desktop library misses a
symbol in ours. OpenSSL and Kerberos of 26.04 would, but ours come as whole families, so theirs are never loaded. The build stops at a library that is neither in the folder nor in the list of Debian packages.

**Found on the way, each with a test**
1. *What NetSentinel starts got our libraries.* PyInstaller names our folder in `LD_LIBRARY_PATH`. With v2.9.4's
   libraries on Ubuntu 24.04 and 26.04 `gio`, which opens links on GNOME, and `notify-send` end with "undefined symbol", and
   on 26.04 `curl` too. The variable is gone right after the start; only the web engine's program gets it, from a small
   starter in its place (`packed_linux.py`).
2. *An update broke the running app.* PyInstaller opens the program's file for each page that is opened later, and after an
   update that is another file: "Error -5 while decompressing data". It reads `/proc/self/exe` now, and the bar at the top asks
   for a restart.
3. *A second start was a second NetSentinel*, with the same database. Only Windows had a guard. Now `flock` on Linux and macOS.
4. *Started in the tray on a desktop without one*, it could neither be seen nor ended. It waits 20 seconds for a tray, which can
   come up later at login, and then goes to the taskbar.
5. *The window's own buttons were empty boxes*: characters of a font that only Windows has.
6. *Texts were cut.* 246 columns have fixed widths, made for Segoe UI. Numbers are 7 % wider in the font that a stock Ubuntu
   takes instead (Noto Sans), and 19 % in DejaVu Sans, on a bare system: ports in `Active Connections` read "443…", and in the quick reference of `IP Calculator`
   "/10" to "/32" all read "/…". The app brings Selawik (`ui/linux_fonts.py`, 132 KB), Microsoft's free font with the widths of
   Segoe UI, and the check that no text is cut on any page, until then for Windows only, runs on Linux too.
7. *Signs were empty boxes* on a desktop whose fonts do not have them. A stock Ubuntu has them all; with Noto Sans but
   without its symbol fonts 27 are missing, with Cantarell and Liberation 48, "✗", "⬡" and "＋" among them. The app brings a
   font with the signs and no letters (265 KB, made from the Noto fonts by `tools/build_signs_font.py`).
8. *On Fedora and openSUSE the system's certificates were not found*, because OpenSSL looks in the places of the system that
   it was built on. An address with the certificate of one's own company was "from an authority that this PC does not trust".

**Start at login:** a file in `~/.config/autostart` (`autostart_linux.py`). GLib, which GNOME and others read it with, started
the right program from ten odd folder names. The entry of an AppImage that is gone goes on with the one that runs now.

**Tried** with `tools/try_linux_packages.sh`: older version, update, both maps as a normal user and as root, removed, removed
with everything, the AppImage; with systemd: a stranger refused, a member let in, not root, update, removed while it ran.
- Ubuntu 24.04: all of it, in a container, and on a stock kernel with AppArmor and FUSE in a virtual machine. There the service
  gets 1.7 ("OK") from `systemd-analyze security`, uses 9 MB, and the AppImage's helper starts after a typed password.
- Ubuntu 26.04: all but the service. Its systemd does not start in this workspace, which has only the old cgroups.
- **Open until the branch check has run:** Ubuntu 22.04, Debian 12 and 13, and the service on 26.04. Its first run
  (29 December 2026) stopped at the build: GitHub's machines have no `libxcb-shape.so.0`, which Qt asks for. v2.9.4 was built
  there without it, and PyInstaller only warned. The three lists of packages name it now.

**Needs a real PC:** the password window of GNOME and KDE, the tray and the start at login on both, Wayland, an NVIDIA card.

**Before 23 March 2027:** GitHub retires its Ubuntu 22.04 machines on 17 April 2027, and jobs on them fail on 23 and 30 March, 6 and
13 April already ([announcement](https://github.com/actions/runner-images/issues/14254)). The release, the branch check, `ci.yml`,
`codeql.yml` and `promote-release.yml` name them. The build can move into the container `ubuntu:22.04`, which keeps the packages
working on Ubuntu 22.04 and Debian 12, or to Ubuntu 24.04, which ends both. The other jobs only need the newer name.

## 16. The snap (step 5)

`snap/snapcraft.yaml` takes its files out of the finished `.deb`, so both are the same program. Base `core24`, where Firefox
stands too, so most PCs have it and its graphics drivers already; a later move to `core26` is small. Strict confinement.

| | Window | Service `net-helper` |
|---|---|---|
| Runs as | the user | root for its first lines, then `_daemon_` with `cap_net_raw` only |
| Plugs | `network`, `network-bind`, `home`, `desktop`, `desktop-legacy`, `wayland`, `x11`, `opengl`, `browser-support`: all connected by the store itself | `network-bind` (for its socket) and `network-control`: **the user connects it once**, `sudo snap connect netsentinel:network-control` |
| Data | `~/snap/netsentinel/common/NetSentinel`, which snapd does not copy at each update; reports in the user's own `Documents` | none |

**Why the ping is in the helper.** A stock Ubuntu lets no ordinary program ping (`net.ipv4.ping_group_range` is `1 0`); the
system's `ping` has a right of its own, which nothing inside a snap gets. The plug `network-observe` would give it, but also a
list of every connection on the PC. Before the command, NetSentinel measures how long an ordinary connection takes
(`modules/ping.py`), and one line above all pages names the command. It goes away by itself a few seconds after it was typed.

**What the sandbox closes, and what was done**

| Closed | Instead |
|---|---|
| Programs of the system: `ip`, `arp`, `nmcli`, `resolvectl`, `ssh` | netlink for addresses, router, neighbours and adapters, by IPv4 and IPv6 (`nethelper/netlink.py`) |
| The key ring, where the passwords of every program lie | The Secret portal: the desktop keeps one secret for this snap, and with it the app encrypts a file of its own (`modules/snap_passwords.py`). GNOME has it since 2020, KDE since 2024; without it the page says that the password was not saved |
| Another program's browser, to print a PDF | The web engine of the maps prints it (`ui/print_pdf.py`), now on every Linux: a stock Ubuntu has no Chrome either |
| `/proc/net/tcp` and the names of other programs | Active Connections says that a snap may not see them |
| NetworkManager | WiFi Networks says so. When this PC's own lease ends comes from the kernel (`modules/linux_net.py`); which server gave it stays unknown |
| `~/.ssh` and `ssh` | Login Test says so |
| Which DNS server really answers (`/run/systemd/resolve`) | Network Info names the service on the PC that stands in between, 127.0.0.53 |
| The system's font settings: the links in `/etc/fonts` lead nowhere | Ubuntu's come along, and `FONTCONFIG_PATH` names their folder. Without them a colon in an address was one pixel wide |

**Tried on 2026-12-29** with snapd 2.78 on a stock Ubuntu 24.04.5 (kernel 6.8, AppArmor and seccomp of the whole sandbox) in a
virtual machine. Two parts of the store stood in for by hand: the base, made with the recipe of `core24` from Ubuntu's own
packages, and `mesa-2404` likewise.
- The program starts, draws both maps, and every page was opened once with the command typed and the ones that listen once without.
- The helper: account `_daemon_`, `cap_net_raw`, `NoNewPrivs`; an ordinary user, root, and a program of the same user outside
  the snap were refused. It notes each caller once, never what it saw.
- Passwords with the real GNOME key ring: window closed, password typed, and read again after a restart.
- Tray icon, notifications, start at login (snapd starts the entry that Settings writes), links, folders, files, PDF.
- An update keeps the command and the history; removed, nothing is left.

**Open until the branch check has run:** the store's own base and graphics drivers, and what its checker (`review-tools`) says.
`tools/try_snap.sh` tries the life of the snap there and in every release.

**Needs a real PC:** Wayland, an NVIDIA card, the tray on GNOME and KDE, KDE's own secret.

**The store.** Uploading and connecting by hand need no permission. That the store connects `network-control` by itself has
to be asked for in its forum, once the snap is there. The same design (one service with the plug, a window without it, the
caller checked) was granted to another snap in November 2026. The store first wants to trust the publisher; for known projects
it asks for a year of active development and regular users, and our first commit is from 29 April 2026. So expect "not yet".
There is no rule against snaps that were made with an AI's help. On 5 December 2026 the store team wrote that it is thinking about
one, because of mass uploads.

## Sources

- Trials: 2026-12-28, Ubuntu 24.04.5, kernel 6.18 (workspace) and stock 6.8.0-163 (virtual machine), Python 3.11,
  PyInstaller 6.20, PyQt6 6.11.0, scapy 2.8.0. v2.9.4's Linux file came from the release page, checksum compared.
- Fault A on other versions: the driver's packages with everything they depend on, from archive.ubuntu.com on 2026-12-28,
  loaded by that version's own `ld-linux-x86-64.so.2 --list`.
- snapd's rules, read in its source (`d0b0555`, 2026-12-18):
  [network-control](https://github.com/snapcore/snapd/blob/master/interfaces/builtin/network_control.go),
  [network-observe](https://github.com/snapcore/snapd/blob/master/interfaces/builtin/network_observe.go),
  [network](https://github.com/snapcore/snapd/blob/master/interfaces/builtin/network.go)
- Snap Store: [reviews, process and criteria](https://snapcraft.io/docs/reference/administration/process-for-aliases-auto-connections-and-tracks/) ·
  [the same design, granted](https://forum.snapcraft.io/t/auto-connect-network-control-firewall-control-and-system-observe-for-wasta-traffic-cop/53874) ·
  [publisher to be verified first](https://forum.snapcraft.io/t/auto-connect-request-network-control-for-awacino/53715) ·
  [AI-generated snaps](https://forum.snapcraft.io/t/flood-of-ai-generated-snaps-how-will-ongoing-maintenance-be-ensured-in-the-snap-tore/54213)
- The snap, read on 2026-12-29: [the Secret portal for snaps](https://snapcraft.io/docs/how-to-guides/snap-development/use-the-secret-portal/) ·
  [KDE's side of it](https://bugs.kde.org/show_bug.cgi?id=466197) ·
  [accounts for a snap's service](https://snapcraft.io/docs/system-usernames) ·
  [graphics drivers](https://ubuntu.com/docs/snapcraft/9/reference/extensions/gpu-extension/) ·
  [what a request must say](https://forum.snapcraft.io/t/about-the-privileged-interfaces-category/43831)
- Separate programs: the FSF's GPL FAQ, "MereAggregation", as quoted [here](https://lwn.net/Articles/999921) and
  [here](https://www.python.org/pipermail/python-dev/2004-January/042312.html). gnu.org itself could not be opened.
- Manual pages `capabilities(7)`, `unix(7)`, `pkexec(1)`; Debian's `ieee-data` (copyright file) and `wireshark-common`
  (README.Debian); [Chromium as root](https://crbug.com/638180).
