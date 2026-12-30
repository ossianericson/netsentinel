# Changelog

All notable changes to NetSentinel are documented here. The current version summary lives in [README.md](README.md#changelog); the full history is below.

---

### v2.9.6

**Fixed**
- `Speed Test`: closing NetSentinel ends an automatic speed test at once. The app took 3 seconds longer to close, and Ookla's `speedtest.exe` could run on without it
- `Hardware`: NetSentinel no longer closes by itself when you remove a router or modem that answers slowly, or change its address or password

### v2.9.5

**Added**
- NetSentinel has packet code of its own (`nethelper/`, reached through `modules/capture.py`) and no longer contains scapy, whose licence and that of PyQt6 do not fit into one program. The pages that listen need what they needed before: Npcap and administrator rights on Windows
- Linux: two packages with an icon in the menu, a `.deb` for Ubuntu and Debian and an AppImage for every other Linux. They replace the one file, which had to unpack itself at every start (`packaging/linux/`). [How to take your history along](README.md#from-v294-or-older)
- Linux: NetSentinel needs no `sudo` any more. A small helper that can do nothing else listens to the network (`modules/net_helper.py`). With the `.deb` it is there for administrators; the AppImage asks for an administrator's password when you click Allow listening. From source it is off: the switch is `experimental/net_helper`
- Linux: `Settings` › "Start NetSentinel automatically when you log in" (`modules/autostart_linux.py`)
- Linux: NetSentinel also builds as a strictly confined snap, for the Snap Store (`snap/snapcraft.yaml`). Its sandbox closes three things: `WiFi Networks`, `Active Connections` and `Login Test` say there that the other packages can do that. [How it works](docs/spikes/linux-network-helper.md)
- `modules/oui_table.py`: the maker of a device comes from the IEEE's current list, with the ranges of small makers too. More devices get a maker, and about 2 of 100 another name than before, mostly because the company was renamed

**Changed**
- Linux: `Port Scan (TCP)`, `Port Scan (UDP)` and `Full Device Discovery` work without `sudo`, with ordinary connections (`modules/plain_probes.py`). The pages that listen to the network say what Linux needs, and no longer speak of Npcap
- `Hardware`: the ASUS integration uses the new generation of its library (`asusrouter` 2.0), which knows Wi-Fi 7 devices and a second 6 GHz radio. Checked against a simulated router: [tell us](https://github.com/ossianericson/netsentinel/issues/new/choose) how yours does

**Fixed**
- `Network Map` on Linux ended the whole app on an updated Ubuntu 24.04, 25.10 or 26.04, and everywhere when NetSentinel was started with `sudo`. With `sudo` it shows its Classic view
- `Network Map`: the view that you used last comes back. After every start it was the interactive one
- `Bandwidth Usage`, `App Traffic`, `IoT Behaviour`, the Traffic Overlay and the live view of `Protocol Visualizer` say when they cannot listen to the network. They looked as if nothing was going on
- `Bandwidth Usage`, `App Traffic` and `Broadcast Storm` keep up with a much faster line, and say so when packets came too fast to count
- `Bandwidth Usage`: addresses that are meant for a group of devices are no longer listed as a device
- Linux: devices and the router are found where the commands `ip` and `arp` are not installed (`modules/linux_net.py`)
- Linux: links open and desktop notifications show on newer systems. Every program that NetSentinel started got NetSentinel's own, older libraries, and on Ubuntu 24.04 with GNOME it ended with an error (`modules/packed_linux.py`)
- Linux: on Fedora and openSUSE, NetSentinel knows the certificates that the system trusts, such as those of your company
- Linux and macOS: the buttons that minimise, maximise and close the window were three empty boxes
- Linux: texts and signs are complete on every desktop (`ui/linux_fonts.py`). The app brings Selawik, Microsoft's free font, which is as wide as the one on Windows. In the desktop's own font values were cut, such as the ports in `Active Connections`, and signs like "ⓘ" and "✗" could be empty boxes
- `IP Calculator` on Linux: the quick reference shows every prefix. "/10" to "/32" all read "/…"
- `Network Health Report` on Linux: Export PDF needs no Google Chrome any more (`ui/print_pdf.py`). A stock Ubuntu has none, so it never worked there
- Linux: the DNS server that NetSentinel shows and measures is the real one. On Ubuntu it was 127.0.0.53, a service on the PC itself that remembers answers, so every DNS server looked fast
- Linux: logs and reports go to the Documents folder in the language of your desktop, such as "Dokument". A folder "Documents" that is there already stays in use
- `Home`: "RTT higher than usual" no longer appears for a change of a few milliseconds. On Linux, which measures tenths, 0.3 ms that became 0.6 ms was a red line
- `Tools & Wake-on-LAN` names the real place of the list of known devices
- An empty table says why it is empty in its middle. The sentence stood far to the left
- Linux: `DHCP Leases` and `Network Info` show when this PC's own lease ends, also where NetworkManager does not run
- Linux: messages, tips and help name what Linux has. They asked for administrator rights, Npcap, the Control Panel or the Windows Credential Manager
- `DNS Zone Map`: a long result no longer pushes the page out of the window
- Linux and macOS: whoever opens NetSentinel while it runs in the tray gets its window back. It started a second time, with every alert twice
- Linux: "Start minimised to the system tray" puts the window into the taskbar on a desktop without a tray. NetSentinel ran there where nobody could see or end it
- The notice about a new version no longer tells Linux and Mac users to run `winget`, which only Windows has
- `802.11 Monitor` on Linux says that it is not available there. It stayed at "Starting monitor mode…"
- `Settings`: the search finds the startup options ("startup", "log in", "autostart"). Only "tray" found them
- `Automation Hooks`: the templates "WoL on Join" and "Log to File" do their work in the installed app, also in the rules that you made with them. They only brought NetSentinel's window to the front
- The programs contain the licence texts of PyQt6 and Qt
- `Speed Test`: automatic tests are saved with the 4G/5G signal of your modem. Only tests started with the Run button were
- `Hardware`: the page of a device says why its last check failed, for example because no password is saved. It went on showing the old values without a word, and Test could stay at "Testing…"

### v2.9.4

**Changed**
- No device gets a warning because of its brand. A Nest Wifi was "high", an Amazon Echo and many Apple devices "medium", whatever they did. What is known about a router or access point is a tip now, and a warning is for what the scan saw itself
- `Network Grade`: "Network Device Safety" counts the devices that `Device Risk Score` rates High or Critical. Until that has run it says "not measured"; it used to count brands
- `Device Risk Score`: no points for the maker of a device
- `Threat Intel`: "Addresses on the lists" and "Domains on the lists" instead of "Blocked". NetSentinel compares with these lists, it blocks nothing
- `Hardware`: Test on the page of an integration saves the password that you typed and tests that one. The box "Remember in OS Keychain" is gone, because without the saved password the device cannot be read
- Side menu: no amber dot after an ordinary start. The pages that need administrator rights still say so

**Fixed**
- `Uptime & SLA`, the scheduled report and the weekly mail: the figure for 7 or 30 days shows once there is that much history. "100 % in 30 days" could stand there minutes after the first start
- `Trend Forecasts`: it fills by itself and says how many days are missing until its forecasts are reliable. It asked for the Network Logger, which it does not need, and was green without a week to compare with
- `Root Cause Correlator`: it names the checks that have a result and those that have none. "No fault was found" no longer appears when nothing was measured
- `Rogue Bridge (STP)` and `Broadcast Storm`: a check that could not listen to the network says what is missing, Npcap or administrator rights, instead of "Nothing to list"
- `Devices`: the verdict stays in view when the window gets smaller, until you set the width of a column yourself
- `Inventory Changes`: it says how sure the type of a device is. After a scan it read "unknown" for most of them
- `Inventory Changes`: the details of a NAS, a streaming stick, an iPhone or a Mac list the services that go with it, such as Plex, Netflix or iCloud
- Mesh points that your router integration reports are known as your own equipment: they raise an alert when they go offline, and `WiFi Networks` no longer calls them a channel conflict. One that is unplugged is one alert
- `ARP Spoof Watch`: a sender without an address (00:00:00:00:00:00) is no longer reported as an attack
- `Custom Triggers`, `Service Heartbeat` and `Lab Mode`: the first trigger, service or exercise no longer starts a network scan. An exercise about your devices says so when none is known yet
- `Availability History`: the charts count the same devices as the tile above them. The two internet addresses come first and are marked "(internet)"
- `TLS & Exposure`: on the empty page the fields for host and port stand above the button that reads them
- macOS: the app shows its version. It called itself 0.0.0

### v2.9.3

**Changed**
- Pages without data yet: the start button stands right under the title, so it is on the screen of a small laptop too. `App Traffic`, `Bandwidth Usage`, `ARP Spoof Watch`, `802.11 Monitor`, `DHCP Leases` and `Config Snapshots` had two of them
- `Devices`: the name is the brightest word in its row, and every maker has one spelling ("TP-Link", not also "TP-Link Corporation Limited"). The registered name shows when you point at it

**Fixed**
- `Devices`: what a device calls itself and what it answers now come before its maker. A PC with an ASUS board, an Amazon Echo or a TP-Link plug is no longer called a router or mesh point, and a Mac no longer an iPhone. Of 50 typical home devices, all 50 are named right; before, 21 were, 21 were unknown and 8 wrong. Stored devices are corrected at the first start, and a type that you chose stays
- `Network Logger`: it goes on while its file is open in Excel. Results wait until the file is free, and after five minutes a new file beside it takes them; the page says which file is in use. Before, the log stopped without a word and the page went on saying "running"
- Background service: the log of the day survives an update of the app and a second start, and Windows starts the service again after a crash
- `Device Risk Score`: "Gateway device" is said of your router only, not of every device that was taken for one
- `Root Cause Correlator`: a smart plug, bulb, speaker or doorbell that floods the network is named
- `Config Snapshots`: if you set a baseline, set it again once, because the corrected types count as changes
- `Speed Test`: the start button is at the top. It was off the screen on most laptops, like the reason why a test had failed. The gauge and the results are in view without scrolling
- Buttons that cannot be used look switched off. 343 of 413 looked the same either way
- Stop is on only while something runs, and start is off meanwhile: `Bandwidth Usage`, `IoT Behaviour`, `Scheduled Scans`, `ARP Spoof Watch`, `App Traffic`, `802.11 Monitor`, port scans, `Login Test`, `Full Device Discovery` and `Windows Shares (SMB)`
- Port scans, `Threat Intel` and `Geolocation Map` say what to type when the field is empty. `Threat Intel` no longer answers "not in local blocklist" to something that is not an IP address

### v2.9.2

**Changed**
- Windows and macOS: the app is a folder now. It no longer unpacks 763 MB into the temp folder at every start. In our tests on Windows it opens in about half the time, and Setup is about 160 MB instead of 438. The first start removes what older versions left there
- `Hardware`: adding a router asks for your user name where the router has one. Only "admin" (OpenWrt: "root") was ever tried

**Fixed**
- `Hardware`: AVM FRITZ!Box, ASUS, Netgear, OpenWrt, MikroTik and UniFi can be added in the installed app. It did not contain their libraries, and four of the six asked their router for things that it does not have. Synology routers show their devices; that list was always empty. Checked against simulated routers: [tell us](https://github.com/ossianericson/netsentinel/issues/new/choose) how yours does
- `Hardware`: these seven and Home Assistant do not try a refused password again every few minutes. Routers count that, and ASUS then lets nobody in, the owner included
- `Hardware`: a device that was off for longer is checked again when it is back. After about half an hour it stayed unwatched until the next start of the app
- `Hardware`: at the start of the app, the values saved last are shown with their real time. They read "just now" and went into the modem and mesh history as if measured just then
- `Hardware`: a new password typed on the card is used, a typing error in the dialog no longer deletes the one that worked, and "Forget" removes every copy. When something fails, the card says what in whole sentences: wrong password, no answer, or what is missing on the router
- "NetSentinel closed unexpectedly" no longer appears after you shut down or restart the PC while the app is running
- An update closes the app that is running in the tray, and an update that stops half-way leaves the version before working
- The background Windows service that Setup offers works. It could not be installed or started, and the uninstaller could not remove it
- The list of fonts for the charts is kept between starts. The installed app read every font on the PC at each start

**Security**
- Windows: started as administrator, the app no longer loads its libraries from a temp folder that other programs of the same user can write to

### v2.9.1

A correctness release. Every tool was checked against known answers, and the ones that were wrong are fixed. The full technical list is in `docs/internal/changelog-v2.9.0-detail.md`. (v2.9.0 was never published: its build stopped first. This is the same release.)

**Added**
- Simple menu, optional: an "Everyday" section with eight everyday tools at the top of the side menu, and every other page under "More tools". Nothing is hidden. Choose it at the end of the tour or in Settings → Display
- `Ctrl+K` finds pages by everyday questions such as "who is on my wifi" or "printer offline"
- `MQTT / Home Assistant` works in the installed app: the library it needs is now included
- Internet Down alert, on by default: one alert when your internet connection stops working and one when it is back. Switch it off under `Notifications` → Alert Rules

**Changed**
- Figures you may see move after this update, because they were wrong before: uptime (a slow device counts as up; time this PC was off its network does not count), per-device bandwidth (was 8× too low), `App Traffic` totals (downloads are counted), `Device Risk Score` (open ports count) and `Network Grade` (a failed check caps it at C)
- An outage takes two failed checks in a row; a single lost ping lowers uptime but raises no alert
- A phone, tablet or watch counts as offline after ten minutes without an answer, because it skips pings while it sleeps. Every other device is asked again before it is called offline
- "Slow" is measured against what is normal for each device instead of one limit of 150 ms for all, and `Uptime & SLA` counts a device as down from the second failed check in a row
- Several devices that go down together are one alert and one recovery, and the same finding is one alert and then a daily reminder
- `Login Test` signs in with your SSH key only. It asks for no password and stores none
- `Inventory Changes` first shows who joined and who left. Slow answers and missed checks, most of the list on a normal day, are one click away, and your choice is remembered
- Phones, tablets and watches that sleep are no longer rated "Degraded" or "Critical" in `Uptime & SLA` and the reports. Their figures stay
- "Your network last week" on Home says how much of the time your internet was up, not the average of all devices, which was low because phones sleep
- The Dashboard, `Network Timeline`, the status bar and notifications say what happened in words and by name ("iphone-anna left"), not "192.168.1.30 LEFT"
- `CVE Lookup` compares your version with the affected versions in the CVE database, so already fixed CVEs are left out, and so is an old entry that names no version range. It lists the 10 most severe per service
- `Custom Triggers` on `uptime%` and `loss%` can fire differently: `loss%` was always 0, and a host without data no longer fires

**Fixed**
- One question, one answer: whether the internet works, how many devices you have and how much was up read the same on Home, the Dashboard, the pages, the status bar, the reports, the weekly mail, the shareable card and the browser dashboard. One lost ping no longer reads "Offline", and Home no longer says "All clear" without internet
- `What's Wrong?`: without internet the answer comes after about half a minute instead of two and a half, and is one answer instead of three. A dead DNS server is explained in words, one lost ping is not "the internet link keeps dropping", and "nothing wrong" lists only what was really checked
- Secure connections work on PCs where Windows has not fetched all public root certificates yet, such as a new PC or one used only with Edge or Chrome. Threat lists, the update check, the download test and alerts by mail could fail there, and `What's Wrong?` blamed the line
- The app fits small screens, and Windows at 125 % or 150 %: nothing is cut off or squeezed, and the first window is no larger than the screen
- A change of theme reaches everything at once. Many texts, tables and cards kept the old colours until the next start
- The dark bars at the top and bottom are readable in both themes
- The app starts up to a second faster
- `Help & Reference`: the "I want to…" list and What's New were cut off in the middle of the sentence, and the walkthrough named buttons and pages that do not exist
- `Network Health Report`: the window no longer stands still while a PDF is made
- "View" on an alert, `Ctrl+K` and the device card open the device in `Inventory Changes`. For every device with a name nothing happened
- The first start after an update from before v2.6.0 no longer reports every guest of the past year as gone
- The daily "all quiet" notification said "0 devices"
- `Network Logger`: its page follows the running log again
- The browser dashboard called every device "authorized", strangers too. It says who is on the network and who left
- Devices: a MacBook, Intel laptop or games console is no longer named "Google Nest, HIGH risk". Devices already stored under the wrong name are corrected at the first start, also when they are away. Google devices are rated by what they are, and a mesh point or smart-home hub that sends IPv6 router adverts is a check, not an alarm
- `Port Scan (TCP)` reported closed ports as open. Results stored before this version correct themselves at the next scan. Its Stop button works, and a full-range scan shows how far it is
- `TLS & Exposure` could not read any certificate, and `Rogue Bridge (STP)` and `DHCP Rogue Monitor` could not detect what they are for. All three work now
- Your router, the mesh points and the devices you watch are checked from the start. That happened only after a scan in the same session, and a watched device that was off during a scan was forgotten, so no "back online" came
- A laptop taken to a place that uses the same addresses as your home reports nothing at home as offline
- Router, NAS and printer certificates that are self-signed from the factory raise no alert
- A scan that failed no longer looks finished and clean: `CVE Lookup`, `WiFi Networks`, `Login Test`, `Windows Shares (SMB)`, `Exposed to Internet`, `Full Device Discovery`, `Port Scanner` and the packet-capture pages say what went wrong, and `Monitor Status` gives no all-clear for them
- `What's Wrong?` and `Root Cause Correlator` name the router or the ISP when the internet is down, instead of "DNS lookup failed"
- `Hop-by-Hop Trace` shows packet loss (it was always 0 %)
- ISP Accountability Report: one interruption counts once, a fault of your own router is not presented as the ISP's, and nothing measured is "not measured" instead of "no outages"
- `Network Health Report`: Export PDF contains the report, and Copy Summary copies text
- The shareable card shows your provider instead of your public IP address
- `Security Overview` keeps its findings after a restart, and more open findings lower the grade
- `Exposed to Internet` reads PPPoE and newer routers, and recognises a shared address (CGNAT)
- `Windows Shares (SMB)` gets an answer from the device, and says "anonymous access" only after an anonymous login worked
- `OS Detection` is honest about its confidence. Macs were "Linux, High" and Windows 11 was "Windows XP, High"
- `Broadcast Storm` no longer says "CONFIRMED SABOTAGE" on a quiet network
- `ARP Spoof Watch` starts from known addresses on Linux and macOS, and treats a device with two addresses as information. One attack is one alert, and it names the intruder; it could accuse your own router
- `Availability History` draws every check one minute wide (it was 24), so short outages are visible, and its uptime counts every device instead of the six in the chart
- `Cloud Metadata Probe` names the one device that answered instead of marking every device HIGH
- `Network Logger`: a night asleep no longer stretches an outage, and one interruption that hits several targets is one outage
- `Uptime & SLA` opens the device you click, sorts by number and never rounds up to 100 %
- `Trend Forecasts` shows real packet loss, and marks a forecast from a few samples as low confidence
- `Service Diagnostics` tells "no connection" from a DNS problem, and slow from failed
- `DNS Benchmark` times your DNS server instead of this PC's cache
- `Speed Test` shows a latency for every server, and its averages no longer mix servers
- `DNS Zone Map` finds printers, speakers and cameras (its question was malformed)
- `Home Automation` no longer names a TP-Link router "Amazon eero" or a Samsung phone "Apple HomePod", and scans every device each time
- `Network Info` and everything that uses the gateway read the adapter in use on Windows, not a disconnected Wi-Fi, dock or VPN. The WiFi Signal and SSID columns are filled
- `DHCP Leases` no longer shows this PC's lease on every other device, and lists the addresses in use on Linux and macOS too
- Linux: a scan no longer lists your router and nothing else now and then: its two captures could hold up the command that reads the device table. It also finds devices on systems without the `arp` command (package `net-tools`)
- Linux: logging the signal of a 5G modem, a mesh router or a hardware plugin works. The choice was stored in one file and read from another
- macOS: a scan left out about one device in three, those with a leading zero in a part of the hardware address
- `WiFi Networks` names the 6 GHz band, is read correctly on Linux and macOS, says why no network is listed, and calls no neighbour's hidden network "safe to ignore"
- `WiFi Heatmap` shows your own network instead of the average of all networks in range
- `Syslog Viewer` honours the time zone in the message; `SNMP Trap Receiver` names standard traps and acknowledges informs
- `IPv6 Devices` lists devices only, and `Active Connections` can be filtered on UDP
- `Automation Hooks` for joined and left devices run; they depended on alert rules that are off by default
- `MQTT / Home Assistant`: connecting twice no longer starts an endless reconnect loop, and devices that come back turn on again
- The scheduled full scan in Settings runs. It was switched on, moved to its next date and never started. A scan that came due while the PC slept waits until the network is back
- The app no longer closes by itself when you refresh `Availability History` while it loads, press Verify this fix on `What's Wrong?`, or close the plugin window or a device's login window while it is still loading
- Started as administrator, an installed NetSentinel shows the same devices, names and history as a normal start. The first start as administrator used to make a second, empty database in the program folder. If you already have both, each start keeps its own and nothing is moved; to use one, close the app and delete `NetSentinel.db` and `NetSentinel.ini` in `C:\Program Files\NetSentinel`
- macOS: your history is kept in your Library folder instead of inside the app, where every update deleted it. To keep the history of v2.8.0, copy `NetSentinel.app/Contents/MacOS/NetSentinel.db` to `~/Library/Application Support/NetSentinel/` before you replace the app
- Settings that every start undid stay as you set them: the time of the weekly digest and of the daily briefing, the schedule, folder and off switch of the automatic reports, and the AbuseIPDB key, which was deleted
- Saving a report, a picture or a template to a folder that is gone tells you so. Some of these buttons closed the app, others did nothing
- The app no longer closes when the disk is full, and what you made (Custom Triggers, Automation Hooks, map positions, heatmap surveys) is still there afterwards. Saving one more trigger on a full disk used to empty the whole list
- The app no longer closes when the system's password store refuses: a Linux PC without one, or one that is locked. A token or key that could not be stored works until you close the app, and says so. Passwords in a store that was locked at the start stay there
- The two plugin wizards write a working file whatever you type, and never over a plugin that you already have. A very long name closed the app
- `What's Wrong?`: Cancel works at once, and the cancelled check no longer stops the next one. A check you leave in `Lab Mode`, a trace you stop or an earlier `Port Scanner` scan no longer adds its result to the next one
- `Inventory Changes` opens at once. A long list, such as a month in a home full of phones, froze the app for half a minute at every refresh, went back to the top and closed the details you had open
- No more short standstill once a minute in homes with many devices, and an app that stays open for weeks no longer needs more memory every day (it was about 130 MB a week)
- `Email me this report` on Home sends a readable page: the mail used to show its source code. The app no longer stands still while it is sent, and says why when it was not
- `Scheduled Scans` no longer announces every device as new at each start, and nightly and weekly checks run only when they are due
- `CVE Tracker`: Import from Scan no longer freezes the window, and the scheduled re-check really asks the database again
- `802.11 Monitor` stops when asked on a quiet adapter. `App Traffic`, `Bandwidth Usage`, the traffic overlay of the `Network Map` and the live view of the `Protocol Visualizer` ran on, unseen, when stopped within their first second
- `Notifications`: alerts reach Slack, Microsoft Teams (Workflows app) and Discord as a normal message, `ntfy` alerts are delivered (none ever was), and Telegram accepts device names with an underscore
- `Notifications`: "Send Test Alert" says "Sent" only when the service accepted the message, and otherwise why not. It also uses the stored password after a restart
- `Notifications`: a channel limited to certain rules under Advanced Routing also gets Internet Down when it gets Host Down, and a channel with no rules stays silent after a restart
- Error messages explain a failure in plain words instead of showing the raw system error
- README, help and feature reference are checked against the code; the README has a new "Is it safe to run?" section. From source, Python 3.11 or newer is needed
- Store artwork: the title was white on a see-through background and disappeared on light pages

**Security**
- REST API: `/dashboard` answers only to this PC's own name. A website could otherwise have read it, API key included
- `Login Test` tries once. It could try a wrong password up to 17 times, which can lock an account
- `Active Connections`: an unused function that could send remote addresses to ip-api.com is removed

---

### v2.8.0

**Changed**
- First run: one four-step guided tour (scan, your devices, your Home page, What's Wrong?) replaces the welcome screen, the old tours, "Run first-time setup" and the four page hints; it opens Devices when they are listed and ends on Home
- Home shows only the scan card before the first scan, then one next step under it; cards without data, "Did you know?" and the feature adverts are gone
- The app always opens on Home, and pinning a page keeps the current page
- Scan progress on Home and in the status bar is in plain words; a large network gets one question, "Scan this network?", instead of a warning bar
- Security Overview, Network Grade, Devices, Device Risk Score, CVE Lookup, DHCP Rogue Monitor and TLS & Exposure say what they will show and offer one button; the panel returns if the scan is cancelled or fails
- Toasts wait until the tour is over and then show only errors, warnings and actions; messages nobody has to act on were removed
- An open menu follows the page, wherever the page is opened from
- Tips open only on a click; pages with Tips open scroll instead of squashing or cutting their content
- The Network Map follows the theme and redraws on a theme switch; its Export, Share and Reset buttons sit beside the Interactive/Classic tabs
- Colour emoji removed from buttons, titles, tabs and empty states; long free text is cut with "…" and shown in full on hover
- The rail says "Start" under Getting Started

**Fixed**
- Home, Dashboard, status bar and Devices share one device count from the last scan; a ping cycle no longer resets it
- The header, Home, tray and Quick Check share one verdict, "Not assessed" until a scan has run; only problems the user should act on change it
- Devices that do not answer a ping are stated, not shown as faults or packet loss
- The first scan is a baseline: no "19 new devices joined" alert
- The weekly card waits for 24 monitored hours and covers only those
- False messages: "Monitoring is off" while the logger runs, security grade A with nothing checked, "Security audit not run" after one, a port scan that never ran called stale
- "Restart guided tour" works; it looked for the tour in the Settings window
- A host added to TLS & Exposure is checked at once, without a network scan
- Every "&" in menus, buttons, tabs and pinned pages shows; a source test fails on a new label with a single "&"
- Cut-off text on Security Overview, Uptime, IP Calculator, Threat Intel, SNMP, Inventory Changes, the Devices "Verdict" column and others
- The Tips button was white on white in the light theme
- A click outside the menu while it was starting to slide open was ignored, and the menu opened anyway
- A first scan that finished while the user was leaving Home moved them to Devices; the tour now goes by the page the user picked, not the page still fading out
- Three tests failed only on macOS or Linux: a protected Qt call, the message-box title that macOS does not show, and a fixed wait shorter than a slow runner's animation

---

### v2.7.6

**Added**
- Review card: one line under a finished What's Wrong? result, once the app has been started on 3 separate days; shown at most twice, 30 days apart, never after the review page was opened, and hidden when the diagnosis found the network down (`modules/review_prompt.py`, `ui/widgets/review_card.py`). State is kept in local settings only
- "Rate NetSentinel" in Help and in the Ctrl+K palette; the Store build opens the Store review page, other builds open GitHub Discussions
- Chaos harness: `AI_REPORT.md` lists new ERROR lines and `worker_error` warnings from `netsentinel_app.log` per phase, and `systematic_test.py --nav-only` checks navigation without clicking anything

**Changed**
- Discovery sends TCP SYN probes only when the ARP sweep finds nothing, which cuts Take Snapshot from about 80 s to 10 s on a local /24; the SYN result used to be discarded after 7 s and is now kept
- Config Snapshots: Take Snapshot shows discovery progress. It scans no ports, so its snapshots show "—" for ports and are left out of port comparisons
- Chaos harness: the focus heartbeat no longer takes focus from the command palette, every navigation is confirmed from the breadcrumb, and a page that was not reached fails the sweep (RULE-CHAOS4)
- Docs: the 2026-12-15/16 chaos run is logged in `docs/chaos-testing.md`, and README no longer claims that earlier sweeps confirmed all 68 pages

**Fixed**
- Config Snapshots: Take Snapshot failed on every click, because the discovery result was emitted through a signal typed as a list; a failed or blocked discovery now shows an error and stores no snapshot
- Overview grade panel: "Uptime" and "Device Safety" linked to pages that do not exist; they open Availability History and Device Risk Score
- Settings > Active Integrations: five "Configure →" links did nothing; they open Network Logger and Service Heartbeat
- Hardware > Suggested: "Open" on an active plugin goes to the plugin's own page instead of a removed one
- `tests/test_nav_label_registry.py` traces link targets held in tables, dicts and variables, so a dead link of this kind fails the suite (RULE-NAV3)
- Shutdown: a Deco poll stops before its next router request, and the shutdown log names the device whose worker is late

---

### v2.7.5

**Changed**
- Chaos harness: every button that opens a file dialog is skipped, with `tests/test_monkey_file_dialog_blacklist.py` as the guard; harness and app exceptions are counted separately; the scan/navigate phase checks that the page really changed and limits main and child memory separately
- Docs: the 2026-12-14/15 chaos run is logged in `docs/chaos-testing.md` (10 h 36 min, clean, both sweeps 69/69)

**Fixed**
- Network Health Report accepted a relative output folder and wrote reports into the working directory; Apply Settings, Generate Now and Open Folder now refuse a folder that is not a full path, and `ReportScheduler.generate_now()` raises before it writes (ARCH RULE 23)
- Network Health Report: when a report failed, Generate Now stayed disabled on "Generating…" and the page showed only an error count; the button now comes back and the page says what failed (RULE-SURF1)
- Two CodeQL `py/side-effect-in-assert` alerts in `tests/test_network_map_page.py`

---

### v2.7.4

**Changed**
- Docs: the 2026-12-14 v2.7.4 chaos run is logged in `docs/chaos-testing.md` (4 h 42 min, 0 hangs, both sweeps 69/69; crash-log growth from the Geo Map import file dialog, which the harness does not yet skip)

**Fixed**
- HTML report, PDF export and Full Report failed whenever a scan had found a device (since v2.1.13): `report_html.py` passed `d.get(...)` as an eager `getattr` default, which raised on every real `DeviceInfo`/`BPDUInfo`; `tests/test_getattr_eager_default.py` guards the pattern (RULE-LINT9)
- Threat Intel froze the window for about 19 s after Update Feeds: the 5,000-row table was filled with `insertRow()` per row beside cell widgets; it is now sized once and fills in under 1 s
- Geolocation Map froze for about a minute per redraw with the risk heatmap on, plotting all ~28,500 feed addresses; it now plots the 500 most confident (RULE-PERF2)
- Active Connections: the detail panel's Address column (Local, Remote, EXE Path) never appeared; `tests/test_layout_already_parented.py` fails on any layout built with a parent and then passed to `addLayout` (RULE-UI4)
- After the first Network Map visit every Dashboard page became a native window, so menus such as the Network Logger's "+" source picker logged "must be a top level window"; only the map's web container is native now (RULE-WIN30)
- Network Map always opened on Classic and saved "classic" over a chosen Interactive view at every startup; the saved view is kept and restored once the web view loads (RULE-QS3)

---

### v2.7.3

**Fixed**
- Ctrl+K and the rail search button opened the "Unhandled Error" dialog instead of the command palette: the v2.7.2 legacy-nav removal deleted `_NavBuilderMixin._MONITOR_PAGES`, which `_build_palette_items()` still reads; the constant is restored and `tests/test_command_palette_items.py` runs the real method
- `tests/test_self_constant_reads.py` fails on any `self.<CONSTANT>` read in `ui/` that no class defines (RULE-LINT8)

---

### v2.7.2

**Added**
- Network Info (this PC's IP, gateway, DNS, DHCP lease, adapters and router admin links) is a rail page under Discover, with help and Feature Guide entries; before, only the hidden pre-rail sidebar reached it

**Changed**
- The pre-rail flat sidebar is removed; the activity rail is the only navigation, and `tests/test_no_legacy_nav.py` fails on any flat-sidebar building block in `ui/`
- Threat Intel words a local blocklist hit by its confidence: 80 or more reads red "THREAT", 50–79 reads amber "Suspicious" with what the feed saw, below 50 reads "Listed"
- Threat Intel parses a feed download before it replaces the saved copy; a download with no usable addresses or over 16 MiB keeps the saved copy, and no feed line may match a non-global address or a range wider than /16
- Probe Targets: an HTTPS check whose certificate cannot be verified says so instead of "No answer"
- Network Grade uptime, the ISP report, the ISP complaint and the forum post leave out a test address this network blocks, as the Root Cause findings already did
- Startup device re-enrichment runs on a worker thread instead of the GUI thread; it stops between rows on shutdown and runs again at the next startup

**Fixed**
- Starting to the tray after a session that ended maximized skipped the nav build, so opening the window showed an empty rail beside the old flat sidebar (v2.7.1 Store build with "Start minimised" on)
- Shutdown ran past its 3 s deadline: the pre-scan ping sweep and the launch-time port sweep did not stop when asked; both now stop between hosts, a stopped sweep stores no snapshot, and the shutdown log names every worker still running
- Threat Intel: an address on two feeds kept the last entry read, so NetAPI (confidence 60) replaced Emerging Threats (70) for 905 addresses; the highest confidence now wins
- Startup re-enrichment and scans named some vendors differently, so devices flipped vendor on every scan; re-enrichment now uses the scan's order

---

### v2.7.1

**Added**
- Threat Intel: a third feed, NetAPI Nightwatch, lists the IPv4 addresses that attacked NetAPI's honeypots in the last 48 hours (CC BY 4.0). Its hits are weighted at confidence 60, below Emerging Threats' 70, and `PRIVACY.md` lists `netapi.com` (#58)
- Geolocation Map: "Import a .mmdb file..." checks that the file is a City database (GeoLite2-City, GeoIP2-City, DB-IP City Lite) before it replaces the current one; a failed import keeps the old one (`modules/geo_locator.py`)
- `PRIVACY.md` lists every internet connection the app makes, with what it sends, when, why and how to turn it off; `docs/privacy-policy.md` is an exact copy. `tests/test_privacy_policy.py` fails when the code names a host the policy does not list
- Device classifier recognises H3C, Tenda, Mercury, Phicomm, Netis, FiberHome, Ruijie, EZVIZ, Yeelink, Lumi (Aqara), Roborock and Dreame; Skyworth, Changhong, Konka, Honor, Meizu and Nubia confirm a hostname match

**Changed**
- Services a network blocks now say so: Threat Intel names each feed that used its saved copy or is missing, and reads "Could not test" in violet when no feed downloads and none is saved; Speed Test shows "Could not test your speed" in violet and sets the scan state to `not_testable` when no server can be reached; the GeoLite download error points to the import
- DNS leak test runs ten parallel lookups. Without a VPN it never reports a leak; with a VPN, two or more resolver operators that are not known public resolvers count as a possible leak. A failed or disabled test shows "Could not test" in violet, and JSON export gives `null`
- Pure-Python speed test results are marked low accuracy and no longer trigger a speed-drop alert
- Threat feed cache moved from `%APPDATA%` to `get_app_data_dir()/threat_feeds`; existing files are moved once at startup and keep their dates
- The HTTP check and DNS latency probes are timed with `perf_counter`, so LAN latencies no longer read 0 or 15.6 ms
- `tplinkrouterc6u` updated to `~=5.45`

**Fixed**
- Scheduled speed tests failed after the pinned server was retired; a missing pinned server now falls back to a server near the saved location, then to automatic selection, and each backend failure is logged before the next is tried
- The pure-Python speed test backend crashed with a `NameError` on every call
- Speed Test did not always keep a typed location; it is now saved on every keystroke
- The default Probe Targets HTTP check (`https://1.1.1.1`) and the Health Check's Cloudflare row read "No answer" on PCs where Windows had not yet downloaded the issuing root certificate; the check now trusts the Windows store plus certifi's bundle, with verification on
- mDNS reverse lookups read non-ASCII names ("张三的iPhone.local"); the old parse cut "Åsas-iPhone.local" to "iPhone"
- A screen reader or other accessibility client reading the splash screen at startup could add a `0x8001010d` entry to the crash log
- Alt+1 did nothing; it now opens the Dashboard
- Code scanning: a cyclic import between `speed_tester_backends` and `speed_tester_servers` (CodeQL #1681, #1682) is gone, since the cascade now passes the server fetcher to the pure-Python backend, and the test HTTPS server requires TLS 1.2 or later (CodeQL #1680)
- `tests/test_threat_intel.py` failed on macOS: its fixture did not redirect the home folder, which is where macOS keeps the app data folder
- The Threat Intel status line was cut off at narrower window sizes; it now wraps
- Plugin registry download failures showed raw error text and a wrong hint; they now show a plain-English message
- In-app help, the Feature Guide and the docs described features the app does not have: Login Test checks SSH only, Exposed to Internet reads the router's UPnP table, Threat Intel checks the IPs you choose, the web dashboard answers on this PC only, and plugins are not sandboxed

**Security**
- The startup device re-enrichment pass looked vendors up online even when online MAC vendor lookups were turned off in Settings; it now respects the setting

---

### v2.7.0

**Added**
- Probe Targets: "Test these targets" checks the unsaved form and shows one row per target with its time or the reason it failed (`modules/probe_check.py`, `workers/probe_check_worker.py`, `ui/pages/settings_probe_check.py`)
- Probe Targets: "Use this network's DNS servers" fills the DNS resolvers field with the system's IPv4 servers, unsaved
- `modules/probe_reachability.py`: a target that never answers while other checks prove the internet works is treated as blocked on this network, not as an outage, in the Network Logger uptime finding, the traceroute finding and the What's Wrong? connection watch. Home shows a Warning whose button opens the Probe Targets card. `experimental/probe_reachability_hint=false` restores the old behaviour

**Changed**
- A scan that changes a device's type records a `class_changed` event with source `scan`; before, the label changed without a trace
- `NetSentinel-cli scan --format csv` writes the same file as the app's CSV export, with a UTF-8 byte-order mark. Scripts reading it should open it with `utf-8-sig`
- The connection watch's probe helpers moved to `modules/layer_watch_probes.py`

**Fixed**
- Devices that v2.6.2 and earlier labelled "Router / Gateway" only because they searched for a gateway are reset once at startup, and the next scan identifies them again. The real gateway and types you set yourself are not touched
- mDNS queries were read as if the sender were describing itself, so a device could be labelled from records about other devices
- A passive announcement before the first scan could replace a restored device label, for example a Deco gateway turning from "Mesh Network Node" into "Router / Gateway" at app start
- The device history logged a false "Unknown Device" type change after scans for devices named by the mesh or a router plugin, about 620 per device in ten days on the reference network
- Vendor lookups, ordinary scans and the Home Automation page reset a device's stored confidence and private-MAC flag, and a scan that could not identify a device reset its label's confidence to 0
- A vendor lookup or a manual edit marked a device that had been gone for days as just seen
- The load test reported "0.0 Mbit/s" when the network throttles the test server; it now says the test could not measure, gives the reason and points to Probe Targets
- Home's "Advanced settings" link did nothing; it now opens App Settings
- CSV reports had a blank row between devices when opened in Excel on Windows

---

### v2.6.3

**Added**
- `modules/chart_fonts.py`: charts fall back to an installed system font for Chinese, Japanese, Korean, Thai and other non-Latin text, so device names and SSIDs no longer draw as empty boxes (Network Map export, Live Graph, History, Speed Test and the other matplotlib charts)
- `modules/arp_identity_triage.py`: ARP Spoof Watch triages every owner change as MITM suspected, uncertain, address reassigned or identity change likely, from device history (privacy MAC, same vendor, stale owner, churn-pool address). The gateway, both MACs answering, a new MAC keeping a second IP and 3+ owner flips are never softened. Reassignments raise no alert, likely identity changes go to the new Info rule `ARP_IDENTITY_CHANGE` (off by default), and MITM stays `ARP_SPOOF` Critical. `arp/identity_triage=false` restores the old alerting
- ARP Spoof Watch page: a Severity column, rows coloured by the triage, earlier Info rows escalate when a later event proves an attack, and a right-click menu (Copy row, How to Fix, Mark as known device identity change)

**Changed**
- Probe Targets apply live: after Save, background monitoring probes the new hosts from its next cycle, the Hop-by-Hop Trace target follows unless you typed your own, and a running Network Logger offers "Restart logger". Before, background monitoring kept the old hosts until NetSentinel restarted while the DNS-latency check already asked about the new ones
- `probe-settings.json` stores only the fields that differ from the defaults (`"format": 2`), so a later change to a default reaches users who customised other fields. Files saved by v2.6.2 still load; the next Save writes the new form
- Each derived probe value depends only on its own field: blanking the load-test URL or changing the resolvers no longer moves the offline banner's reference hosts or the DNS correlator's ping list. The offline banner follows the TCP / TLS hosts field
- Probe Targets names the field it rejected ("Ping hosts: 'goo gle.com' is not a valid hostname.") and opens Advanced destinations when the field is there, instead of one message for all 14 fields
- DNS advice no longer tells you to switch to Cloudflare, Google or Quad9, which may be blocked on your network: Network Grade names the fastest resolver from your own DNS Benchmark, and What's Wrong?, alerts, Service Diagnostics and the Network Logger lessons point to the DNS Benchmark
- The Live Graph colours lines by order, so custom probe hosts no longer all draw grey, and the Custom Triggers internet example uses the first host background monitoring probes
- CSV exports (Inventory, CVE, Network Logger, alert history, report CSV and the data-export ZIP) start with a UTF-8 byte-order mark so Excel shows non-ASCII names such as "小米路由器" or "Åsa" correctly. Scripts reading them should open them with `utf-8-sig`
- New test guards: no fixed public resolver address in user-facing text (`tests/test_no_public_resolver_advice.py`), CSV writers use `utf-8-sig` (`tests/test_csv_excel_encoding.py`), and every module that builds a chart installs the fallback fonts (`tests/test_chart_fonts.py`)

**Fixed**
- ARP Spoof Watch raised "Classic MITM attack pattern" whenever DHCP handed an address to a different device; the background watch verdict and red flyout dot now count only actionable events, and a displaced owner answering again raises one `DUAL_CLAIM` per address instead of one `IP_TAKEOVER` per flip
- A gratuitous ARP announcing another device's address never raised `IP_TAKEOVER` or `GATEWAY_HIJACK`, and a poisoner's later announcements read as Info self-announcements
- An SSDP M-SEARCH for an Internet gateway labelled the device that sent it "Router / Gateway". Only NOTIFY and search responses are read now; devices already holding the wrong label are not repaired
- The import linter (commit gate and `tests/test_import_lint.py`) skipped new untracked files
- A damaged `probe-settings.json` was ignored without a trace; it now writes one warning to the app log, and the Probe Targets card shows an amber note until the next Save
- The probe settings file was read and validated on every DNS sample on the GUI thread; it is now re-read only when it changes

---

### v2.6.2

**Added**
- `modules/probe_settings.py` and the Probe Targets card (Settings → Monitoring): choose the ping, TCP/TLS, DNS and HTTP destinations that What's Wrong?, the Health Check, the DNS benchmark, the Network Logger and background monitoring test against, with IPv6, download, load-test, public-IP and DNS-leak endpoints under Advanced destinations. Saved to `probe-settings.json` in the app data folder and never changes system or router DNS. `NetSentinel-cli probe-targets` prints the profile for `tools/diagnose-network.ps1`, and the Windows service can read one through `probe_settings_path` in its INI. Contributed by @two4i6 (#57)

**Changed**
- With the default targets, the Network Logger's DNS probe and the DNS benchmark resolve `www.google.com` (was `google.com`), the name the connection watch already used; the Health Check names its ping targets by address; the connection ladder's last row reads "HTTP connectivity check" (#57)
- ISP vs Router reads any mix of answering and silent public resolvers as "Partial connectivity". Before, only Google answering while Cloudflare did not counted as partial; other mixes read "Inconclusive", or blamed the ISP when OpenDNS still answered (#57)
- Network log analysis compares the hosts the log actually recorded: a hostname failing far more often than an IP address is now a Warning ("Hostname and IP probes have different failure rates") instead of a High "DNS resolution failing", because ping results alone do not prove DNS failed (#57)
- What's Wrong? is easier to find: it is second in Getting Started, and the connection-lost banner on Home opens it ("Diagnose →"). Its start screen says the connection watch is shown live
- What's Wrong? results: the ladder keeps the whole connection watch (60 checks folded into 30 marks), result cards keep their natural height instead of stretching around empty gaps, severities read Info/Warning/High/Critical (RULE-A3), and the back link reads "← Dashboard"
- The top-bar status reflects a fresh High or Critical What's Wrong? diagnosis for up to 1 hour
- New test guards: an `rgba()` theme token or `alpha()` output never reaches `QColor`/`QPen`/`QBrush` or a matplotlib colour (`tests/test_rgba_token_consumers.py`), a widget is never kept under a second attribute name (`tests/test_widget_alias_guard.py`), and a word-wrapped label is never added with an alignment (`tests/test_wrapped_label_alignment.py`)

**Fixed**
- Run Diagnosis on What's Wrong? also started a full network scan, which on a home network flushed the DNS and ARP caches and swept the network it was measuring (RULE-UX5)
- A "Verify this fix" re-check that could not run said "✓ Fixed!"; it now says "Couldn't check"
- Colours with a hex alpha appended rendered wrong because Qt reads 8-digit hex as `#AARRGGBB`: the Deco "client list incomplete" warning was a solid crimson bar, failed rows in Alert History were near-black and the Home sparkline bars were invisible. Five sites now use `alpha()` or `QColor.setAlpha()`, and `tests/test_qss_hex_alpha.py` is an AST scan over every syntactic form
- The device page's warning banner left an empty coloured bar after the warning cleared, and every later message showed no text (`ui/pages/plugin_device_page.py`)
- The empty-state description was cut off on Service Heartbeat, Rogue Bridge (STP), Broadcast Storm, WiFi Networks and DNS & Stability (RULE-UI2)
- The test suite reached the developer's real OS keyring (530 reads and 695 deletes of real secrets in one run) and real profile folders (a test snooze rewrote `notification_snoozes.json`), and left a `netsentinel-test-*` temp dir behind after every run (887 had piled up). It now uses an in-memory keyring (`tests/_hermetic_keyring.py`) and a session temp profile, and deletes that dir on exit (RULE-T8)

---

### v2.6.1

**Added**
- `ui/widgets/grade_coverage_box.py` — the Network Grade coverage box: lists the checks not yet measured and links each to where it is measured, with Run Health Check and Run Speed Test in place

**Changed**
- Network Grade scores Download Speed from your newest Speed Test of the last 7 days, as a share of your plan speed or, with no plan set, of the median of your recent tests. It no longer reads the Health Check's 2 MB download, which on the reference line read 54–77 Mbps against an Ookla median of ~490 Mbps. Download's "Fix this →" runs a Speed Test in place (`modules/speed_drop_detector.py`, `modules/network_benchmark.py`)
- Network Grade gives no letter below 4 of 8 checks ("N/A") and names the missing checks; a partial grade reads "A on 6 of 8 checks", and a coverage box links each missing check to where it is measured. Every grade surface (Home ring, Dashboard, Monitor Overview, tray) handles N/A
- The ISP report, complaint email and "Copy as Markdown" forum post quote a real Speed Test (server, city, time) and the per-server medians, or say "not measured". The Health Check calls its probe a "Quick 2 MB download check"
- Speed Test asks once for your plan's download speed and shows results against it ("N % of your 500 Mbps plan", amber below 60 %), with a dashed plan line on the history chart
- Speed Test says which server it tests against: "● Pinned: <server>, <city> [Unpin]" or "○ Not pinned". Clicking a server pins it; a pinned server missing from today's list is named as missing and still used, as scheduled tests already did
- The speed history chart draws tests on other servers with hollow markers and shows a point's server on hover. Rank, monthly average, the drop banner and the scheduled `BASELINE_DROP` alert compare against the same server once it has enough tests
- Devices: double-clicking a row opens the device popover instead of Port Scan (TCP); "Rename…" and "Change type…" lead the row menu; a new Name column shows the name alerts use; a type you set outranks the detected type everywhere
- Devices: "Show on Geolocation Map" and "Check IP (AbuseIPDB)" are offered only for public addresses
- The guided tour says a device can be named, retyped or watched, and states what alerts by default

**Fixed**
- A speed test that measured nothing (0 Mbps, or a ping over 10 s) was shown and averaged as 0 Mbps. It is now shown as failed, marked with a red × on the chart, and left out of averages, baselines and the digest
- App health reported the scheduled speed test as OK when its last run measured nothing
- Run Speed Test also started a full network scan, and the command palette's "Run Speed Test" started a scan and no test
- A device name known only to the Deco app or a router plugin never reached the database, so the Name column, device popover and alerts fell back to the device type (`MetricStore.fill_missing_hostname()`)
- Devices "By Node": the first click on a section header did nothing, and clearing the search folded every section
- The Rename and Change type dialogs swallowed a failed save; they now report it and stay open

---

### v2.6.0

**Changed**
- Device alerts are now opt-in per device. A device going offline, losing packets or slowing down alerts only if you marked it (right-click it on Devices → "Alert me if this device goes down") or if it is your router or a mesh node. NetSentinel no longer guesses which devices matter from vendor or device type: on the reference network that guess raised 94 Critical alerts in 5.3 days for a TV, a games console and two tablets. Every outage is still recorded in Availability History and the Network Timeline. Behind `experimental/alert_model_v3`, on by default
- Alerts are sorted into Network, Watched device, Security and Insight. Insight alerts (trend forecasts, RTT anomalies, grade changes and the like) are never Critical and never pop up; they stay in Alert History and the Morning Briefing. Measured on the reference data: 22.4 alerts a day (17.9 Critical) became 1.7 a day (0 Critical)
- Saved alert on/off switches are reset to the new defaults once, on the first launch with the new model, because automated UI testing had flipped them. RTT Anomaly is now off by default; ARP Spoof, Rogue DHCP, New Internet Exposure and New CVE are on (each runs only when its monitor is on). A one-time Home card explains the change and links to Devices
- Device alerts name the device instead of its address: "Living-room TV (192.168.68.51) went offline", and the recovery says how long it lasted: "… is back online after 34 min". The name is your own label, then the hostname, device type or vendor (`MetricStore.get_device_display_name()`)
- Alerts about an ongoing problem now speak once per problem, not every few minutes. A condition that stays true (host down, packet loss, service down, unstable jitter, mesh node offline, modem signal drop, IP churn, slow responses, router or modem unreachable, slow DNS) alerts when it starts, sends one reminder every 24 hours while it lasts, and closes when it recovers. Measured before the change: 146 modem-signal alerts for about 46 real episodes (`modules/alert_types.py` `INCIDENT_RULE_TYPES`)
- An open problem stays open across a restart: NetSentinel reads the still-open alerts from the last 24 hours on launch, so a problem that is still there is not announced again, and one that ended while the app was closed is closed on the first healthy reading (`AlertEngine.load_open_incidents()`, `MetricStore.get_open_incidents()`)
- Pop-ups and push notifications are reserved for Critical alerts, security alerts and infrastructure alerts (router/modem unreachable, mesh node offline, host down, service down), plus any rule you picked for a channel yourself. Everything else goes to Alert History only. A "back to normal" notice is sent only to the channels that told you about the problem (`modules/notification_router.py`)
- One scan produces one notice: three or more new devices, or three or more newly opened ports in one sweep, arrive as a single summary alert. Five or more devices "leaving" in the same scan is treated as a scan that missed them, not as departures, and multicast/broadcast addresses are never reported as devices
- A modem signal drop needs 3 bad readings in a row by default before it alerts

**Fixed**
- The modem signal-quality (SINR) drop threshold could never go below 0 dB, so a modem that normally runs at a few dB flagged ordinary readings as drops. The threshold is now the modem's usual level minus two standard deviations
- A 5G connection reported as `ENDC` (5G non-standalone) was not recognised as 5G, so switching between 5G modes looked like a downgrade and a real drop from 5G to 4G was missed. A downgrade is now a condition that lasts until the modem is back on 5G
- "Router/modem is not responding" fired when it was this PC that had lost its network connection. Those polls are now ignored, and several devices failing at once are reported as one outage. The alert names the device ("ZTE MC889") instead of an internal ID and no longer shows the raw error text; a plugin that is itself broken (file missing, library not installed) no longer counts as the device being down
- A phone using a private (randomised) Wi-Fi address whose name was already known was reported as a new device every time the address changed
- The Packet Loss alert never closed: it repeated every few minutes for as long as a device stayed silent (71 Critical alerts for four devices in one week) and never said when the device came back. It now alerts once and sends a "responding again" notice, with how long packets were lost, when the device answers again (`modules/alert_engine_cycle.py`)
- Trend Forecast predicted a threshold would be reached 3,600 times too soon ("in ~1 min" for a projection of about 2.5 days) and ignored how well the trend fitted. A trend now alerts only when the fit is good (R² ≥ 0.7), at most as a Warning, and states the rate with its unit (ms/h, %/h) (`modules/trend_analyser.py`)

---

### v2.5.1

**Changed**
- Dependencies: `maxminddb ~=3.3`, `tplinkrouterc6u ~=5.44`, `pycryptodome ~=4.7`; dev tools `ruff >=0.17.6`, `mypy >=2.4.1`, `pip-tools >=7.7.0`, `Pillow >=13.0.0`, and `apm-cli ==0.39.4` pinned exactly so a venv and a standalone `apm` write `apm.lock.yaml` in the same format; Dependabot now ignores `pyqt6-webengine` alongside `pyqt6`
- Chaos harness (`tools/`): the systematic sweep scans for dialogs only after controls that can open one, cutting the pre-sweep from 53 to about 28 minutes; soak memory limits are set from measured no-leak peaks (mild 1,200, moderate 2,200, wild 2,300 MB); and a real-quit close that never reached the app is reported as a harness problem instead of an app hang
- Rules and docs: the chaos run log moved to `docs/chaos-testing.md`, with the 2026-12-05/06 and 2026-12-06/07 overnight runs logged (12 h 51 min and 12 h 59 min, 0 crashes, zero crash-log growth); rule wording audited for scope, enforcement claims and stale facts

**Fixed**
- A webhook URL with no scheme (for example `443`) raised `ValueError` in the delivery thread on every alert instead of being reported. It is now recorded as a failed delivery like any other unreachable URL (`modules/notification_channels.py`). Found by the 2026-12-06/07 chaos run, which logged 38 such tracebacks

---

### v2.5.0

**Added**
- Connection watch in What's Wrong? (`modules/layer_watch.py`, `modules/layer_watch_findings.py`) — "My connection keeps dropping" watches every layer for 2 minutes after the one-shot diagnostics, and "My internet is slow" and "Something else" for 1 minute. Every 2 s one round probes the gateway, the modem management port, ping 1.1.1.1, DNS through the system resolver and directly, TCP 443 to three sites (2 of 3 must connect) and the Windows connectivity check. Each failed round is labelled by the first layer that failed, consecutive failures become episodes, and each failing layer becomes one plain-English finding in the Root Cause Correlator. This catches the case a ping-only check calls healthy: ping and DNS fine while new connections beyond the router fail
- Lost-SYN rate — connects that needed a ~1 s retry or did not finish within 3 s, reported next to download speed and as a "Connections slow to start" finding at 10% or more. Probes that never answer while the path beyond them works (ICMP blocked, modem page unreachable) are reported as not testable, not as outages
- Live layer ladder during the watch (`ui/widgets/connection_ladder.py`) — six rows from this device outward, each with a status dot, the last 30 rounds and the latest value, plus a plain-English "Last drop" line. "Stop watching — show results" ends the watch early and keeps the diagnosis
- Connection watch card on What's Wrong? results — the final ladder and a one-line summary, shown whenever a watch ran, healthy or not
- Step-by-step connection timing (`modules/connection_timing.py`) — every 5 rounds the watch times one HTTPS connection the way `curl -w` does (DNS, TCP, TLS, first byte). The gaps name the slow layer: lost SYNs, slow DNS, loss in the TLS handshake or a slow website
- IPv6 health check (`modules/ipv6_health.py`) — measures the IPv6 fallback delay (a connect in the system's own address order against a forced IPv4 connect, median of 3), and flags half-working IPv6 and a leftover `fe80::` IPv6 default gateway with no global IPv6 address. The route table is read by row structure, never by translated labels (RULE-WIN23)
- One-click path MTU test (`modules/path_mtu.py`) — finds the largest packet the internet path carries with don't-fragment pings to 1.1.1.1. A path below 1500 becomes a low-severity finding naming the router WAN MTU to set; `Path MTU` is added to the metrics and the Markdown export
- Modem readings at each drop (`modules/modem_context.py`) — the ZTE client now reads every carrier (LTE primary, each secondary carrier and the 5G carrier) plus RSSI; schema v24 adds `lte_rssi`, `nr5g_rssi` and `carriers` to `modem_signal_log`. Each drop is paired with the nearest stored reading in the timeline, the export, the beyond-router findings and the watch card, and a reading that stopped updating is flagged
- Optional load test during the watch (`modules/load_burst.py`) — opt-in "Also test under load", off by default: 4 parallel HTTPS downloads for at most 15 s and at most 50 MB (the cap is shown next to the checkbox for metered lines). Lost-SYN under load is compared with idle, and a large gap becomes a "Connections fail much more often when the line is busy" finding
- "I just changed a setting" settle window in What's Wrong? (`modules/settle_window.py`) — adds a 15-minute, all-hosts Maintenance Window that suppresses alerts, and greys out any diagnosis that overlaps it with an amber "Settling after a change until HH:MM" banner. Ordinary maintenance windows do not grey out results
- Network Logger opt-in "TCP connect" check — each cycle opens connections to the watch's three sites on port 443, logs `tcp_ok`/`tcp_ms`/`tcp_lost`, and the analysis adds a HIGH "Ping OK but new connections failing" finding. Older log files without the columns are unaffected
- Connection-watch evidence in the ISP Accountability Report and ISP complaint text — lost-SYN rate, the watch findings, the layer-by-layer timeline and the modem reading at each drop from the last What's Wrong? run that included a watch. Without a watch both outputs are unchanged

**Changed**
- What's Wrong? runs the IPv6 check for every symptom and the path MTU test for every symptom except "can't connect at all"; "Verify this fix" re-runs only the check that raised the finding
- Duration hints follow the symptom ("Takes about 3 minutes" for drops) instead of a fixed "15–30 seconds"
- Dependencies: `scapy ~=2.8`, `maxminddb ~=3.2`, `tplinkrouterc6u ~=5.34`, `pycryptodome ~=3.24`; dev tools `ruff >=0.16.8`, `mypy >=2.4.0`, `pip-tools >=7.6.2`
- `PyQt6`, `PyQt6-WebEngine`, `matplotlib` and `pyinstaller` are pinned to their tested minor versions (`~=6.11.0`, `~=6.11.0`, `~=3.10.0`, `~=6.20.0`). The two-part `~=X.Y` form allows any newer minor, so the release build had pulled Qt 6.12, matplotlib 3.11 and PyInstaller 6.22, none of them tested; Qt 6.12 also stopped `processEvents()` from running pending `deleteLater()` calls, which failed the command-palette leak test on every platform

**Fixed**
- What's Wrong? showed a recovery alert as the problem ("HIGH — Radio signal issue: Your modem's signal is back to normal"). It now picks the newest non-resolution alert per rule and marks it "(recovered at HH:MM)" one severity lower (RULE-ALERT1)
- A Deco login that timed out was reported as a wrong password with `tplinkrouterc6u` 5.44, which wraps the timeout in its own exception. Login failures are now classified by the exception's cause chain (RULE-NET2)
- ARP Spoof Watch, DHCP Rogue Monitor, Rogue Bridge (STP) and IoT Behaviour learning failed before capturing anything with scapy 2.8, which raises `ValueError` for `AsyncSniffer(timeout=...)`. Each sniffer is now bounded by its caller's stop, `join(timeout)` or a timer instead, and `tests/test_scapy_sniffer_contract.py` drives the real `AsyncSniffer` class so a library change like this fails the suite. It never reached a release: scapy 2.8.0 came out after v2.4.0 was built, and without Npcap the capture fails earlier anyway
- Probe timings used `time.monotonic`, which ticks every ~15.6 ms on Windows, so DNS read "0 ms" and the modem stepped 15/31/47 ms. They now use `time.perf_counter`
- The test suite wrote fake What's Wrong? history, plugin-health values and one registry key per isolated-settings test into the developer's real settings; `QSettings` is now redirected to a temporary INI file for the whole suite (RULE-T8)
- Resolved seven CodeQL alerts raised on the new code: `modules/layer_watch.py` no longer re-exports `watch_findings`/`format_timeline` (the deferred imports formed a `py/cyclic-import` with `layer_watch_findings`, which callers now import directly), a connection-ladder tooltip assertion uses exact equality instead of a hostname membership test, and two test files lost a repeated import and a run-once global CodeQL read as unused
- The winget release step could fail right after a correct fork reset: its check read `ahead_by`, which counts upstream's lead and grows whenever upstream merges. It now reads `behind_by`, the fork's own commits, retries a transient HTTP 422 on the reset, and the monthly keep-warm fails up front when `WINGET_PAT` lacks the `workflow` scope instead of with a bare 404

---

### v2.4.0

**Added**
- App-health surface — `modules/app_health.py` and `modules/app_health_catalogue.py` hold a registry of "NetSentinel can't see X" conditions: a monitor whose checks keep failing, a listener that cannot bind its port, an alert channel that stopped delivering, a credential store refusing writes. A condition persists while the fault does and clears on the first success, so a surface shows the fault rather than one retry
- `ui/widgets/app_health_strip.py` and `ui/app_health_bridge.py` — the strip under the Home freshness row and the tray dot that draw those conditions. Each row is a severity dot, what failed, why, what to do next, and a button that opens the page that fixes it; the raw error stays in the tooltip. `Info` conditions never open the strip on their own
- `modules/app_logging.py` — one formatted `netsentinel_app.log` with timestamp, level and logger, configured at all three entry points. Nothing in the tree configured root logging before, so every `log.warning` fell through to `logging.lastResort`: the bare message, no timestamp, into `netsentinel_stderr.log`, and `debug`/`info` were dropped entirely
- `modules/error_text.py`, `ui/error_display.py` and `ui/worker_error_catalogue.py` — the shared what/why/next machinery behind every user-visible failure (RULE-A2), with the raw text one hover away
- `modules/version.py` — an importable version for `modules/` and `svc.py`, kept in step by `bump_version.py`
- `packaging/version_info.py` — a VERSIONINFO resource for all three binaries, read from `app.py`'s canonical version at build time
- `scripts/winget_pr_watch.py` and a winget PR watch workflow — a submitted PR that fails validation is assigned back to us and auto-closed after 8 idle days, so silence is not neutral (RULE-W3)
- `tools/check_error_surfacing.py` — shrink-only ratchets for silent broad handlers, undefined toast kinds, scan labels with no error path, and raw exception text in user-visible sinks

**Changed**
- A failed scan now shows a failure. Every scan label that can go running or fresh can also go error, so a failed run no longer keeps the previous success on the flyout dot and in the Scan Status card
- Worker and export failures say what failed, why it likely failed, and what to try next, instead of showing a raw — and often OS-localized — exception string as the message
- A failed notification delivery is now logged, rate-limited per channel. It previously left only an in-memory, capped delivery-log row, so a broken SMTP password wrote nothing to disk
- The three shipped binaries carry version metadata, and UPX packing is off in all specs. Neither was reaching the build, but an unsigned PE with no VERSIONINFO has no reputation signal at all (RULE-W4)
- The app-health surface ships on. It was introduced behind `experimental/app_health_v1` and the flag was retired once it had been verified live — where it found a failing report scheduler on its own
- `tplinkrouterc6u` updated to `~=5.33` (the only dependency change that reaches the shipped binary, via `modules/deco_client.py`)

**Fixed**
- Service Diagnostics turned its flyout dot **green** on a failed diagnosis: the error slot emitted `scan_complete`, which the dashboard maps to "fresh", captioned with the previous run's verdict
- A scheduled speed test that failed while the page was hidden recorded nothing at all — no status, no history row, no registry entry
- ARP and DHCP watch answered a failed probe by clearing their flyout dot, and an empty dot is the never-run colour
- Network Logger sat on "running" for a logger that had already died
- Four `ToastManager.show_toast` call sites named a method that never existed, and each sat inside the `try` that guarded the work — so a **successful** Export All Data, Copy summary and ISP complaint copy each showed a "failed" dialog carrying the `AttributeError`, and a successful Network Map PNG export showed nothing
- IoT Behaviour wrote Qt widgets directly from a background thread in eight places, and an exception escaping that thread left "Learning…" on screen forever
- An IoT anomaly flood froze the window: `NEW_PORT` fired for every packet to an unbaselined port, so a device answering clients produced one alert per client ephemeral port, and the drain emptied the whole queue in a single tick. Both crash logs stayed byte-identical throughout, so the hang read as a crash to the user and as nothing at all to every log (RULE-WIN28)
- Every fixed-width spin box cut its own value — the Port Scan rate read "500 p" — because the global `QLineEdit` padding also reaches a spin box's internal line edit
- Error toasts cut off their own next step: the action button squeezed the message to 94 px, so the *what to do* half was exactly the part that vanished (RULE-UI2)
- Scheduled reports and Copy summary failed on any real network, on an uptime window that could be `None`
- Detection modules reported probes that never ran as clean: an unreachable AXFR server read as "no zone data", an ARP sweep or TCP SYN that could not run vanished from a "Found N device(s)" verdict, and an SMB host that could not be tested was painted green
- The Network Grade read availability that never reached it, so a device down half the day still scored green; the weekly digest's Grade tile called a method that never existed, always reported 0 new devices, and collapsed its whole uptime table if one device fell outside the 7-day window
- A failed alert acknowledgement hid and destroyed its row exactly like a successful one
- One page measured its storm level twice in two different vocabularies, printing internal risk words like `Storm` and `Clean` as user-facing severity labels (RULE-A3)
- The service, CLI and headless report paths printed raw exception text as the only thing their user sees — including a Windows error verbatim in the system locale
- `netsentinel_crash.log` was held as a buffered file object that was never closed; it is now a raw fd, which is what `faulthandler` wants anyway (CodeQL `py/file-not-closed`)
- Documentation line and page counts had drifted: the README headline, the `dashboard.py` size, and the `modules/` file count

---

### v2.3.0

**Added**
- Session records (`modules/session_record.py`) — a record is written `clean_exit=false` at startup and flipped only by an explicit shutdown, so *not* being marked clean is the signal. Carries the last page reached, which is the only thing that can say where the user was when the OS took the process. This separates "the user quit" from "Windows killed us for memory" from a native FailFast — the classes Partner Center labels *Unknown*, and the ones that produce no traceback and no `faulthandler` entry
- Environment fingerprint (`modules/environment_fingerprint.py`) — measures the ANSI/OEM codepage pair, `GetUserDefaultLocaleName()`, the preferred and filesystem encodings, timezone and UTC offset, and packaging/admin/Npcap state. The v2.2.8 triage had to *infer* each affected machine's codepage pair from its market code; this measures it. Deliberately carries no IP, MAC, SSID, hostname, username or path, enforced by a closed allowlist test — it writes files and sends nothing, so PRIVACY.md's zero-telemetry promise is untouched
- Diagnostic report export (`modules/diagnostic_report.py`), offered from the existing feedback dialog — the environment fingerprint, every session that never shut down cleanly, bounded tails of all four log sinks, and the install channel, all routed through the redactor
- "NetSentinel closed unexpectedly last time" strip on the Home page (`ui/widgets/unclean_exit_strip.py`), with a Send-report action. Dismissal is keyed on the dead session's own start time, so dismissing one crash cannot silence the next
- Log rotation (`modules/log_rotation.py`) in all three entry points, ordered before anything opens a log handle. `netsentinel_crash.log` is explicitly exempt — the chaos harness detects native SEH faults by baselining that file's byte size, so a shrink would read as "nothing new"
- `tools/store_health.py` — pulls Partner Center failure data and diffs it release-over-release, grouped by market × package version × event type. Takes either the analytics API or a Failures CSV, so the analysis works with no Azure app registration
- A monthly winget fork keepalive workflow that resets the fork and fails if the submission token is within 45 days of expiry

**Changed**
- The fatal-error dialog now carries Save report and Copy details buttons, with the traceback behind Qt's Show Details pane instead of in the dialog's main text (RULE-A2)
- The console codec and the crash net are now shared modules (`modules/console_codec.py`, `modules/crash_net.py`) installed by every entry point, rather than logic living at `app.py` module scope
- SMB enumeration runs `net user` only when a domain is supplied. The command has no `\\computer` form — it always enumerates the machine it runs on — so without a domain it described the scanner rather than the target, and reporting the scanner's own accounts as the target's is a worse answer than none

**Fixed**
- `cli.py` and `svc.py` never installed the OEM console-decoding patch, so both shipped binaries carried the exact RULE-WIN21 crash class v2.2.8 fixed for the GUI: `text=True` decodes with the ANSI codepage under `errors='strict'` while console tools emit OEM. `svc.py` runs unattended as a Windows service, where an unhandled `UnicodeDecodeError` has no user present to see it — the service simply stops logging
- `cli.py` and `svc.py` installed no crash net at all — no `faulthandler`, no `excepthook` — so an unhandled exception or a native fault in either binary left no record anywhere
- Nothing anywhere installed `threading.excepthook`, so an exception escaping a plain `threading.Thread` was silently lost. `sys.excepthook` covers the main thread and, via PyQt's routing, escapes from `QThread.run()` — but the SSDP and mDNS discovery threads are plain threads
- `python cli.py --help` raised `UnicodeEncodeError` on stock en-US Windows, not only a localized one: the help text contains `U+2192` and cp1252 cannot encode it. Every non-ASCII hostname, SSID or vendor name the CLI prints was the same crash waiting for a different machine
- Rogue IPv6 router detection matched the English word `Router` in `netsh` output, so the check passed unconditionally on every non-English Windows — a security check that could only ever return "clean"
- WiFi `netsh wlan` channel parsing mis-assigned channels from the second radio onward. The v2.2.8 "structural" fix matched a bare integer on its own line, but Windows 11 emits `QoS MSCS Supported : 0` and `QoS Map Supported : 0` inside each BSSID section, which share that shape. Measured on real output: **7 of 10 BSSIDs read channel 0** before, 0 of 10 after. Channels and signal are now paired by sectioning the block per BSSID instead of zipping two `findall()` lists by index
- Ping and traceroute RTT parsing hard-required the ASCII literal `ms`, which Cyrillic locales translate (`время=44мс`, `<1 мс`), so `icmp_ping()` returned −1.0 — "unreachable" — for every host that answered, and all three traceroute parsers produced no hops at all
- `_parse_traceroute` never reported a Windows RTT, on en-US, always: the unit group was non-capturing and the consumer read a latency only when `system != "Windows"`, so every hop kept its −1.0 default and Service Diagnostics rendered a full column of asterisks
- The POSIX branch of the same function returned `ip=None` for every hop in the C locale. Its pattern was written in the Windows field order (`rtt … ms … ip`), but real `traceroute` prints the address first, so index arithmetic over `m.lastindex` handed back the wrong group
- The `openssh` fallback in credentialed scanning decoded the remote host's output with the local OEM console codepage. The bytes come from the *scanned host*, not the user's locale, so a modern Linux remote's UTF-8 `/etc/passwd` was corrupted on en-US too — `José García` arrived as `Jos├⌐ Garc├¡a` in the Login Test report, silently, because `errors="replace"` never raises. `paramiko`, the same function's other backend, already decoded UTF-8; it is an optional dependency and is not bundled, so the broken fallback was the shipped path
- `sc query type= service state= running` exits 87 with `ERROR: Invalid state= field` — `state=` takes `active`, `inactive` or `all`. The Windows credentialed scan has therefore reported **zero services on every Windows and every locale** since the command was written. Running services are now identified by the untranslated numeric state code, which also correctly excludes the `START_PENDING` and `PAUSED` services `state= active` returns
- SMB `net user` enumeration passed an empty string as a positional argument whenever no domain was given, which Windows reads as a username: exit 1, usage banner, no users at all, on every locale. The account list is now parsed structurally rather than by an English four-word denylist — measured on real output, **8 "accounts" for 5 real ones** before, including the host name out of the header and two words out of the status line, and exactly 5 after. Non-Latin account names, which the `[A-Za-z]`-anchored pattern could not represent at all, now survive
- NetBIOS names were decoded with `ascii`/`errors="ignore"`, which deletes the non-ASCII bytes and returns whatever ASCII survived — so a host registered as `PC-Петров` arrived as `PC-`, a plausible truncated hostname rather than a visible miss
- PDF export built its `file:` URL by string interpolation, so a `#` anywhere in the temporary path — legal in a Windows account name, and `%TEMP%` sits under the profile — truncated the URL at the fragment. Headless Edge then exited 0 and printed **its own "file not found" page as the PDF**, so the export reported success and the user opened a report containing a browser error
- The plugin worker's JSON contract depended on the machine's ANSI codepage: a Python child encodes a piped `stdout` with ANSI while the parent decoded OEM, and the two differ on every Windows install. Both ends are now pinned to UTF-8 — naming the parent's codec alone does not fix it
- winget submission has failed on four releases with "could not be synced". `wingetcreate`'s pre-submit sync is a merge, and the fork's master carries directory-deletion commits for eleven versions that still exist upstream, so a merge preserves them forever and the fork re-diverges within hours of any sync. Submission now hard-resets the fork's master to upstream HEAD, which is the only operation that drops those commits, and the retry loop classifies sync failures instead of burning a rate-limit backoff that could never fix them

**Security**
- Diagnostic reports are redacted through a single extended sanitizer (`modules/report_sanitizer.py`), which now also removes IPv6 addresses (parsed rather than pattern-matched, so clock timestamps survive), SSID values behind their label, and the Windows account name out of `%LOCALAPPDATA%` paths while keeping the path shape that makes a report diagnosable

### v2.2.8

**Fixed**
- `app.py`'s crash handler wrote its last-resort log with no encoding, so a traceback containing non-ASCII device or path names raised `UnicodeEncodeError` instead of being caught, skipping the exit path and leaving no crash report at all
- The crash handler could construct a `QMessageBox` from whatever thread raised, which is undefined behaviour in PyQt6 when a worker thread's exception reaches it; it now logs and returns off the GUI thread, and the same unguarded-`run()` gap is fixed in the bandwidth, app traffic, plugin polling, diagnosis, and REST API probe workers
- Subprocess calls to `netsh`/`ipconfig`/`arp`/`ping`/`net` decoded output with the ANSI codepage while Windows emits the OEM codepage, so any accented adapter or SSID name raised `UnicodeDecodeError`; text-mode subprocess output is now decoded as `oem` with `errors="replace"`
- ICMP ping parsing matched only English "Reply from" output, so a non-English Windows locale reported every reachable host as 100% packet loss; parsing is now driven by the untranslated `TTL=`/`ms`/`(N%` tokens shared by both ping call sites
- Gateway IP, DHCP lease expiry, and firewall-rule checks depended on English month names or command wording and silently failed on non-English locales; they now read `winreg` values and `netsh` return codes directly
- WiFi, SMB, and IPv6 interface parsing matched on English column headers instead of value shape, producing no results outside en-US
- A scheduled scan's "next run" time could spin the GUI thread forever on a non-positive interval, or stay stuck in the past when only one of two call sites accounted for elapsed intervals; both now share `modules/scheduler.next_scheduled_run()`
- Device Changes and outage timestamps were written in UTC/ISO form but parsed as local/naive, shifting every timeline row by the local UTC offset and dropping all Network Logger outage events
- The replacement `sys.stderr` opened in windowed builds named no encoding, so it inherited the ANSI codepage for the **whole process** — every `traceback.print_exc()` and Qt message write went through it. This is the same defect as the crash-handler fix above, one step earlier in the chain, and on hi-IN it is deterministic rather than probabilistic: that locale's ANSI codepage is cp1252, which cannot represent Devanagari at all, so a Devanagari username in `%LOCALAPPDATA%` made the error-reporting stream fail on the very paths it exists to record
- A single `ConnectionResetError` permanently killed the syslog and SNMP trap listeners. Windows raises WSAECONNRESET from a UDP `recvfrom` after an ICMP port-unreachable for an *earlier* datagram — routine noise on networks with aggressive ISP CPE — but the receivers caught only `socket.timeout`, and both workers wrap their receive loop in a single `try`/`finally: receiver.close()`. One stray packet ended the thread for the rest of the session with no restart path and no error shown
- The same stray packet silently ended the SSDP and mDNS discovery threads, whose `except OSError: break` catches `ConnectionResetError` because it *is* an `OSError`, quietly degrading device classification
- `tcp_probe()` caught only `OSError`, missing the `UnicodeError` a bad IDNA label raises and the `OverflowError` an out-of-range port raises — both reachable from user-typed targets in Service Monitor, Private Endpoint and Availability, and neither guarded by the callers
- A mid-body connection reset during Deco login was reported to the user as "check that the password is correct". `ChunkedEncodingError` is a bare `RequestException`, so it fell past the `(Timeout, ConnectionError)` guard and classified as `AUTH:` — which the hardware page treats as *reachable*, so an unreachable router over a lossy link raised no INFRA_UNREACHABLE at all
- The connected-client list was empty on every non-English Windows: the station rows were gated behind the English strings "Number of clients"/"Stations". Rows are now matched by shape — a station row begins with a MAC, while the hosted network's own BSSID sits after a `label :` separator, so the AP is not miscounted as its own client

**Internal**
- Added `tests/test_deco_library_contract.py`, the first tests to exercise the real `tplinkrouterc6u` library instead of a hand-reimplemented or monkeypatched stand-in, guarding three undocumented behaviours `modules/deco_client.py` depends on
- Fixed the macOS and Linux CI failure that blocked this release's POSIX artifacts. Seven locale-parsing tests faked `platform.system() == "Windows"` without supplying the Windows-only `subprocess` constants the Windows branch then dereferences, so they passed on the Windows runner and raised `AttributeError: module 'subprocess' has no attribute 'CREATE_NO_WINDOW'` on both POSIX runners. A shared `fake_windows` fixture now completes the fiction it starts
- Fixed the Windows CI failure that blocked this release's Windows artifacts. `test_speed_test_lifecycle` runs a *real* Ookla speed test against the network, but carried only the `slow` marker — which the default `addopts` does not deselect — so it ran on the GitHub runner and failed the entire release build when a shared, throttled runner took longer than its 120 s wait. That is a verdict on network conditions, not on the code under test. It now also carries the `live` marker its sibling `test_fetch_servers_lifecycle` was already given for exactly this reason; the mocked-backend variants continue to cover the worker's lifecycle on every run
- Closed the last open CodeQL alert (`py/uninitialized-local-variable`). A Deco error-classification test bound `verdict` only inside its `except` branch, so if `_ensure_client()` ever stopped raising, the test would have died with a `NameError` instead of reporting the assertion it exists to make — failing for a reason that hides what it was checking
- Added `tests/test_regional_robustness.py` — the locale/encoding harness. It reproduces a non-Latin username by redirecting the app-data directory to a Devanagari path (the failing ingredient is the path characters, not the OS locale, so this needs no localized VM), pins the OEM/ANSI codepage mismatch against the byte range cp1252 leaves undefined, drives non-ASCII SSIDs and station rows through the parsers, and adds an AST guard so no future text write can omit its encoding
- `_SilentPopen` is now defined unconditionally and only *installed* in a frozen win32 build. While the class lived inside the platform guard nothing could construct it off Windows, so the only reachable coverage was the decoding helper in isolation — which proves the helper correct while proving nothing about whether the shipped path reaches it
- The `sys.stderr`/`sys.stdout` guard is extracted from `main()` as `_ensure_std_streams()`, so its encoding contract is reachable by a test rather than only by running the whole application

---

### v2.2.7

**Added**
- Devices now record what they can *do* separately from what they *are*. A device announcing AirPlay, Chromecast or Spotify Connect proves it can receive media — not that it is a TV — so those announcements are stored as capabilities in a new `known_device.capabilities` column (schema v23) and shown as "Can do" in the Inventory drawer, instead of deciding the device's identity outright. They previously claimed a device type at `high` confidence (0.85), above the vendor/hostname heuristic's 0.70 ceiling, so a device speaking two media protocols alternated identity forever. Measured on the reference network: **69.1% of all 11,248 recorded device-type changes were a passive capability label**, 16 of 34 devices were carrying `Smart TV` or `Streaming Stick` because of it, and an iPhone was relabelled `Smart TV` twice in one day
- `modules/device_reenrichment.py` — a once-per-generation healing pass that re-runs vendor lookup and arbitrated classification over existing `known_device` rows. Every other fix in this release only affects what is written next, so an install carrying a wrong label would keep it until something happened to rewrite that row. It upgrades only — an uninformative verdict cannot displace a real label, it never touches a user override, and it preserves `last_seen` rather than reporting every corrected device as just-seen. Measured on a copy of the live database: 34 rows examined, 8 vendors and 15 device types corrected
- `modules/vendor_hints.py` — `vendor_from_hostname()`, word-boundary anchored so `greenest-server` is not read as Nest. A locally-administered (privacy) MAC carries no OUI at all, so vendor lookup can never answer for one however large the database grows; a hostname is the only remaining evidence. OS names deliberately map to nothing — LibreELEC and DietPi run on hardware from many makers
- `modules/device_classifier_rules.py` — the 79-entry `_RULES` table, split out of `device_classifier.py`, which was at exactly its 780-line RULE-AH1 budget
- A `Computer / Workstation` classification rule. The single most common device class had no reachable path: Intel, Dell, Lenovo and MSI NICs all returned `Unknown Device` at confidence 0.0, because the existing `Windows PC` rule requires an OS family and open ports (445/3389/5900) that a passive scan never has. Placed last so it fills a gap rather than pre-empting anything; ASUSTek and HP are deliberately excluded, since they sell routers and printers on the same OUIs
- `experimental/identity_stable_arbitration` (QSettings, default off) — makes a device's classification a pure function of the evidence set rather than of the order the evidence arrived in, and requires a challenger to beat the stored label by 0.10 before replacing it

**Changed**
- A MAC-registry match is now arbitrated against the vendor/hostname heuristic instead of replacing it. The registry was returned *instead of* the heuristic claim whenever it had an entry, so the one mechanism built to catch "sources disagree" was bypassed for exactly the source most likely to be wrong — the Devices-page tooltip showed the winning claim's confidence beside the losing claim's evidence, with nothing saying they disagreed

**Fixed**
- The curated MAC table was consulted before the IEEE database and its device type was sticky, so it silently overrode both. **58 of its entries contradicted the real IEEE assignment** — a Raspberry Pi named `pinas` rendered as vendor `Microsoft`, type `Games Console`, because `d8:3a:dd` (Raspberry Pi Trading Ltd) sat inside an Xbox block. All 58 are removed, 3 OUIs defined in two dicts are resolved, and every `_LENOVO` entry is gone: all eight were ODM OUIs (LCFC, Wistron, Intel, Dell, Sony) that ship under many brands and identify no product. An IEEE-agreement check over every entry and an AST duplicate-key check now gate the table — both were red before this change
- Hostname classification rules matched inside unrelated words. All 82 patterns used a bare substring search, first match wins, so `iPad-2` classified as `Domain Controller` (it contains "ad-"), `Jonas-PC` as `File / NAS Server`, `Camilla-iPhone` as `IP Camera`, `BRAD-WORKSTATION` as `Domain Controller`, and `natverk-printer` as `Smart TV` — which also pre-empted the print rule further down the list. `ad-`, `nas`, `cam`, `tv` and `dc` are now boundary-anchored, guarded by a corpus of ~150 ordinary given names asserting none of them classifies as infrastructure
- A registry entry could claim a model-specific device type from an OUI shared across a whole product range: `f0:72:ea` was entered as "Google Nest Doorbell", so a Nest Wifi **router** rendered as a `Video Doorbell` at 90% confidence, outranking every other source. An OUI identifies an organisation, not a product
- Devices on a randomized (privacy) MAC showed no vendor at all, beside identical devices that happened to have a real OUI — one `Chromecast-Audio` read `Unknown` while its twin read `Google`. Two separate paths needed the hostname fallback, not one: a mesh-enriched device's name arrives from the router's client list long after the scanner has finished, so fixing only the scanner would have shipped inert for the exact device that motivated it
- Devices-page tooltips were unreadable in Arctic Clean. The earlier fix for tooltip illegibility forced a white foreground against an assumed dark background, but Qt paints the themed near-white tooltip background at that call site — producing white-on-near-white, the same illegibility arrived at from the opposite direction. Tooltips now emit background and foreground together as a pinned pair, so the text carries its own ground whatever Qt puts behind it. The test asserted the hardcoded white and so could never have caught this; it now computes the WCAG contrast ratio of the emitted pair and asserts ≥ 4.5:1
- Every Hewlett-Packard device was a `Print Server`, since HP matched the printer vendor rule on vendor alone; HP now needs a print port or a printer hostname, while Brother and Lexmark still match on vendor. The `Print Server` rule also had no hostname pattern at all, so a device named `office-printer` was `Unknown Device`
- `tools/check_import_lint.py` crashed the whole lint gate with `FileNotFoundError` when a tracked `.py` file was deleted in the working tree but not yet staged — `git ls-files` still lists it
- The device re-enrichment summary above never actually printed. A bare `import logging` inside `main()`'s single-instance-failure branch makes `logging` local to the *whole* function, so the re-enrichment log line raised `UnboundLocalError` on the normal path where that branch is skipped — and, sitting inside its own `except Exception: pass`, left no trace at all. A new gate (RULE-LINT7) now fails on any import that shadows an outer name this way; it models control flow, so the 44 legitimate `try: import X / except ImportError: return` optional-dependency sites are not reported

**Removed**
- The `experimental/identity_arbitrate_registry` flag is deleted rather than defaulted on, following the `native_chrome` precedent: a permanently-on flag is a branch nobody tests. Re-measured across both reference databases (71 `known_device` rows) with the preceding fixes in place, it produced 0 device-type changes and 3 confidence changes, all upward, from genuine registry-and-heuristic corroboration. A test asserts no source file still reads the key

**Internal**
- The macOS release build failed on a test, not on the product: `test_rail_smooth_progress_bar.py` pumped a fixed 0.4 s against a 250 ms animation, and a loaded runner left the final frame unprocessed (`assert 8 == 9`) while the animation code was correct. Because `release` needs all three build jobs, one flaky assertion blocked the release *and* the WinGet submission. The test now polls for its condition instead of guessing a wall-clock duration
- Two CodeQL `py/unused-global-variable` alerts cleared at the source: `device_classifier_rules.py` declares `__all__` (CodeQL counts a cross-file import as no use at all), and `mac_registry`'s run-once guard mutates a dict instead of rebinding a bool (CodeQL reports per-definition, so it cannot see the *next* call reading a flag it just stored). Both are documented as the two ways the local checker is looser than the real scan
- A known limit, recorded because it is unresolved rather than because it bites today: score is not specificity. Better-evidenced but less specific verdicts (`Android Device`, 0.70 from vendor + hostname) can outrank more specific ones (`Tablet`, 0.30 from hostname alone). This is why stable arbitration ships behind a flag; before promoting it, bump `_REENRICH_GENERATION` so existing installs re-run the healing pass under the new arbiter. Baseline figures, the disproven hypotheses, and the passive-window sampling error that briefly mis-recorded a root cause are in `docs/spikes/device-identity-baseline.md`

---

### v2.2.6

**Changed**
- The `RTT Anomaly` alert rule is now enabled by default. It had been grouped with the fixed-threshold rules that ship off, which misfiled it — it learns each host's own normal latency (mean + 2σ) instead of comparing against a constant, which is the property that keeps the others opt-in. Measured at 0.15 alerts/day over 28.8 days of the reference network: quieter than `Modem Signal Drop`, which already ships on. If you have ever pressed Save on the Notifications page, your own choices are untouched

**Fixed**
- "Device gone" and "New device" alerts were identified by IP address rather than by MAC, so on an address shared by more than one device — routine after a DHCP lease is reused, and true of 7 of 20 addresses on the reference network — **acknowledging one device's alert silently muted a different device**, and the two shared a cooldown so the second alert never fired at all. The MAC was already available at every one of those points. Alert history also now shows the device's real name on those rows instead of a bare address
- Devices sharing an address could inherit a neighbour's alert priority: on the reference network 4 device rows were alerting at a tier above their own, 2 of them borrowing the mesh access point's `critical` rating from a shared address
- Jitter was never actually measured for your router, so the `Jitter High` rule had no local data source at all despite being wired for one. The gateway is nominated for jitter sampling from network info that is not always resolved when monitoring starts, and that one empty reading was frozen for the rest of the session — measured on the reference database as 1,067 latency samples for the gateway carrying zero jitter values, against 287 each for the two internet targets. The nomination is now refreshed on every rescan
- Passive mDNS/SSDP observations were attributed by IP because nothing ever resolved their MAC — the v2.2.4 fix that added MAC matching shipped inert, since the ARP lookup it depended on had no caller. A powered-off TV could be relabelled a Router / Gateway and then a Smart Speaker. Verified live: 8 of 8 observations now carry an ARP-resolved MAC, where 6 of 7 previously landed on the wrong device
- An IP claimed by several devices resolved to whichever database row came back first when choosing a display name, which is undefined ordering. Such an address now resolves to the bare address — naming the wrong device is worse than naming none — while addresses with only one nameable device keep their name

**Removed**
- A superseded translation layer on the "What's Wrong?" page that rendered service diagnostics inline, along with two remediation entries only it could produce. The design that shipped opens the dedicated Service Diagnostics page instead; the removed code had no caller outside a test file that described it as an integration test

**Internal**
- `tools/check_orphan_functions.py` plus a CI ratchet: sweeps the tree for functions and methods that only tests reference. This is the shape that let the v2.2.4 passive-observation fix ship completely inert, and it is now caught by the suite rather than by a user report
- RULE-ID1 and a CI guard against reintroducing address-keyed device identity

---

### v2.2.5

**Fixed**
- `device_classifier.py`: `classify()`/`classify_with_evidence()`'s unconditional `vendor_re` gate silently overrode the earlier conditional one, making 9 `hostname_re`-keyed device labels (iPhone/iPad, Smart TV, Streaming Stick, etc.) unreachable whenever vendor lookup failed — exactly the randomized-MAC case those rules exist for
- `python app.py --audit`'s `IDENTITY_CHURN` check used a flat 7-day trailing window and showed a false FAIL on every existing install for a week after upgrading; a meta-table timestamp now bounds the no-op check without affecting the per-device-day churn check
- Removed an unreachable `else` branch in the passive-observation table-row match (CodeQL py/unreachable-statement)

---

### v2.2.4

**Added**
- `tools/identity_replay.py` — read-only measurement harness for device classification churn, the identity-program counterpart to `tools/alert_replay.py`; reports class-change churn per device-day, no-op share, `known_device.device_type` agreement with its own audit trail, confidence coverage, and IP-collision count. Baseline: `docs/spikes/device-identity-baseline.md`
- `modules/device_classification.py` — the arbiter that decides what a device *is* when several sources disagree: `arbitrate()` combines competing classification claims into one verdict, favouring corroboration from independent sources over whichever source ran last, and reducing confidence when sources genuinely conflict instead of silently picking the newest one
- A confidence-and-evidence tooltip on the Devices page's Device Type column, naming why a device is classified the way it is (vendor match, hostname match, open ports, MAC registry hit)
- `IDENTITY_CHURN` check in `python app.py --audit` — fails if classification churn or its no-op share regress past the program's thresholds

**Fixed**
- The device-classification audit trail recorded a "type changed" event even when the type hadn't actually changed — 47.5% of all recorded events on a real 31-device network were exactly this, from a writer that compared against a stale in-memory snapshot instead of the value it was about to write
- Passive mDNS/SSDP device-type observations were matched to a device by IP address, so on any of the (commonly several) IP addresses currently shared by more than one MAC, an observation about one device could silently reclassify a different one
- Five independent classification writers (scan-time heuristic, MAC-registry lookup, DHCP VCI fingerprint, passive mDNS/SSDP, hostname-triggered re-classify) each overwrote `device_type` unconditionally with no memory of competing evidence — measured at 219.5 audit-trail events/day (7.08/device-day) on a stable 31-device network, agreeing with the type actually shown to the user only 23.1% of the time. Every writer now submits a claim to a shared arbiter instead
- `classify_with_evidence()`'s confidence score was computed on every classification and never stored anywhere — `known_device.confidence` was 0.0 on every row of every install. It's now persisted from the scan's own classification and from every passive/DHCP/hostname-sync upgrade that changes a device's type
- Multicast, broadcast and other non-device addresses could still be classified and written into the passive-observation and DHCP-fingerprint enrichment paths despite already being excluded from the main scan write path

---

### v2.2.3

**Added**
- Alerts are now ranked by relevance (confidence + importance tier) wherever a claim list has a cap, instead of raw chronological or scan order — the Home "Action needed" card, the Overview feed and the log hub's critical/warning/other ladder now surface what matters most first
- Eight alert rules — including gateway loss, mesh node drop-off, modem signal drop and unreachable infrastructure — are now enabled by default on a fresh install, instead of every rule shipping off
- New `INFRA_UNREACHABLE` rule: alerts when a modem, router, access point or switch plugin stops responding, and resolves when it answers again
- `MESH_DEGRADED` now actually fires when a Deco mesh node drops offline
- New `DNS_LATENCY` rule: alerts when DNS resolution goes slow, with a self-learned per-network baseline
- Gateway loss (`HOST_DOWN`) now reaches the alert engine from real LAN monitoring, not just the two fixed internet-health targets
- Jitter measurement now feeds the `JITTER_HIGH` rule, which previously had no data source at all
- Devices are now ranked by corroborated importance (critical / infrastructure / personal / transient) instead of a single unreliable "infrastructure" flag, for deciding which devices are eligible to raise an alert

**Fixed**
- The Home "Action needed" card was showing the five oldest unacknowledged alerts instead of the most relevant ones
- A repeat outage on the same device fired a fresh `HOST_DOWN` alert roughly every two minutes instead of once per outage
- The RTT baseline behind `RTT_ANOMALY` could never mature, so the rule could never fire no matter how long a device had been monitored
- `python app.py --audit` misread every genuinely-enabled alert rule as missing its opt-in on Windows, because a stored `"true"` string wasn't recognised as boolean `True`
- An updated bundled plugin (e.g. the 5G modem) could silently stop being polled after an app update, with the only trace being an error on a Hardware page card the user may never open
- Mesh and modem alerts were unintentionally disabled whenever the unrelated "Monitor logging" setting was off
- Multicast/SSDP groups could be tracked and even promoted to "infrastructure" as if they were real devices; a device going offline and back repeatedly re-announced its absence every hour instead of once per departure
- Non-device inventory rows (like multicast groups) were never removed from the device list, and DHCP-server evidence wasn't reaching device role inference
- `Log Hub` and `Hardware` pages could leave background timers running after being closed, or even if never opened

---

### v2.2.2

**Fixed**
- Four more pages started a repeating `QTimer` straight from their constructor — `cert_page` and `uptime_page` (300 s), `service_page` and `maintenance_page` (60 s). The lazy page-builder constructs every page shortly after startup whether or not the user ever opens it, so each rebuilt its whole table for the entire session on a page nobody had looked at. This is the same RULE-WIN18 defect fixed in v2.2.0, in four pages the hand-maintained factory list never covered; `test_page_timer_lifecycle.py` now has a static AST pass that flags any `ui/pages/*.py` connecting to a non-single-shot `QTimer.timeout` without a factory, so coverage can no longer rot silently
- `ui/widgets/skeleton.py` carried the same defect one level down, reached through a helper rather than a page. `insert_skeleton_rows()` started a 650 ms pulse timer stopped only by `clear_skeleton_rows()`, and `ServicePage.__init__` inserts skeleton rows then calls `_refresh()`, which returns early when the page isn't visible — so on a never-opened page the rows were never cleared and the pulse ran all session, allocating a `QBrush` + `QColor` per skeleton cell per tick. Fixed in the widget via a visibility-gated pulse controller, covering all four call sites at once
- `modules/zte_plugin.py::get_status()` built a fresh `ZteMC889Client` and called `login()` on every poll, and `PluginPollingWorker` polls a modem-type plugin every 30 s. Each `login()` creates a new `requests.Session`, whose HTTPS adapter builds an `SSLContext` and calls `load_default_certs()` — so an idle app paid a full Windows certificate-store enumeration plus two extra HTTPS round-trips every 30 s. `get_signal_data()` already re-authenticates itself when a session goes stale, so one cached client is what the class was designed for; the cache is dropped on `ZteAuthError`/`ZteApiError` so a revoked cookie or rebooted modem can still recover
- `time.strftime("Snoozed →%H:%M", ...)` on the Notifications page passed a non-ASCII format string through the C-runtime locale codec on Windows, which raises `UnicodeEncodeError` on a non-UTF8 locale. This was the confirmed trigger for two native `Qt6Core.dll` crashes in the 2026-07-31 chaos run, reachable from both `_bulk_snooze()` and the per-row snooze path
- `ui/pages/timeline_page.py::_render()` tore down and reconstructed every event row on each 60 s refresh — one `QFrame` plus up to four `QLabel`s per event across a 200-event feed. The teardown was correct, so this was never a leak; it was pure churn, and `QFrame`/`QLabel` are C++ objects so tracemalloc could never see it. Rows and date headers now come from pools and are re-filled in place, giving zero widget construction per tick at steady state
- `tools/monkey_test.py`'s own health-monitor restart silently destroyed all tracemalloc history since phase start — `app.py` truncates the snapshot log on every launch (RULE-TM1), and the harness's single end-of-phase copy never saw the earlier process. One 8 h soak lost ~1.5–3.5 h of data this way. The live log is now salvaged to `tracemalloc_pre_restart_<N>.log` before the kill and merged back in chronological order

**Added**
- `tools/vmmap_leak_probe.py` — three-phase RSS breakdown by native region type (startup ramp / steady heap climb / late image jump) without needing gflags or a multi-hour soak
- `tools/umdh_leak_probe.py` — targeted UMDH snapshot pair bracketing the steady-growth window, automating the wait/snapshot timing that caused two documented false starts. Ships with `--manage-ust`, which arms `+ust` and always reverts it in a `finally` — including Ctrl+C, a failed snapshot, and a diff timeout
- `docs/spikes/idle-rss-bench.py` — idle-Dashboard RSS trend over a real `MetricStore`, reporting main and child process RSS separately rather than summed (the WebEngine sawtooth is ±25 MB of noise); plus `docs/spikes/startup-arm.ps1` for per-arm time-to-window
- `--procdump` / `-Procdump` — attaches Sysinternals ProcDump to the launched app so a real fault or stall captures a full dump automatically instead of relying on after-the-fact log correlation (RULE-DBG2)
- `-MildOnly` / `-ModerateOnly` / `-WildOnly` — run a single continuous soak phase at exactly one chaos level, skipping the coverage cycle and both systematic sweeps, which measured 25–28 min each in practice against a 5-min budget estimate and dominated any short targeted re-run
- RULE-CHAOS3, documenting that the chaos harness always writes to `%USERPROFILE%\Documents\NetSentinel\test_output\run_<timestamp>\` rather than the repo's own `test_output\`, and which log to read first

**Changed**
- The chaos harness now refuses to start while gflags `+ust` stack-trace tracing is armed on `python.exe` or `NetSentinel.exe`, naming the exact elevated command to clear it. `+ust` puts a stack trace on every heap allocation process-wide, persists across reboots, and is invisible at runtime — nothing looks wrong, the numbers are just false. Left armed by accident it took app startup from 5.8 s to 99 s and the test suite from 9 min to 68 min, produced two test "failures" that were pure artifact, and invalidated a day of memory measurements. `--allow-gflags` / `-AllowGflags` is the deliberate bypass
- `--tracemalloc` is now opt-in (`-Tracemalloc`) rather than on for every soak phase. An A/B run established that tracemalloc itself caused the mid-soak hangs — 0 hangs and 0 restarts without it, against 1–2 on every prior run, with `cdb` showing the main thread stuck inside tracemalloc's own traceback capture. Its per-allocation cost also distorts the RSS numbers a soak exists to measure, and it never found this leak: the growth is native, which is why five rounds of tracemalloc came back empty
- `--procdump` now uses hang-detection mode (`-h`) instead of exception mode (`-e 1`). Every launch throws a routine, immediately-handled `pybind11::attribute_error` during native-extension startup that `-e 1` cannot distinguish from a real fault — confirmed via `cdb` on 6 of 6 dumps captured across two chaos runs, none of them related to the bug under investigation

---

### v2.2.1

**Changed**
- The red `admin` pill on the six Security Audit flyout items is now suppressed when NetSentinel is already running elevated. The pill is a warning ("you cannot run this as you are"), not a label, so it said nothing to a user who had already elevated — `ui/nav/builder.py::_nav_rail_toggle()` re-evaluates it on every flyout open
- `ui/monitor_state.py::_refresh_section_badges()` now puts an amber left-dot on the Security Audit rail button and appends " — not running as Administrator" to its tooltip when unelevated, so the state is visible before the flyout is opened. `set_left_dot()` is a separate paint slot from the badge, so the existing numeric alert pill is untouched

**Fixed**
- `tools/monkey_test.py`: a long unattended chaos run could click the Settings "Start minimised to the system tray" checkbox, which `app.py` honours by launching tray-only with no window at all. The value is registry-persisted, so every later relaunch in that run — and every future run on the machine — started hidden and `_connect()` timed out with nothing to drive, surfacing as an unexplained "lost focus". The checkbox is now in `_BLACKLIST` on app-lifecycle grounds (RULE-CHAOS2), and a new `_reset_hazardous_settings()` clears an already-set value before each `_launch_exe()` / `_launch_source()`

---

### v2.2.0

**Fixed**
- Root cause of the multi-release memory growth that had survived five rounds of tracemalloc/UMDH/VMMap diagnostics: `ui/nav/lazy_page.py`'s background chunk-builder constructs *every* lazy page a few seconds after startup whether or not the user opens it, so any `QTimer` started in `__init__` ticks for the whole session on a page nobody has looked at. Two offenders, both rebuilding a `QTableWidget` every tick — `ui/pages/connections_page.py` (5 s, full `psutil` socket enumeration) and `ui/pages/timeline_page.py` (60 s, store re-query). `QTableWidgetItem` is a C++ object, so the growth was native and invisible to Python-level profilers, which is why every earlier diagnostic round came back empty. Both timers now start in `showEvent()` and stop in `hideEvent()`; measured on a real Dashboard idling on Home against a real `MetricStore`, main-process RSS went from **+556 MB/hr to −19.6 MB/hr (flat)**
- `ui/pages/security_overview_page.py` ran a 5 s refresh timer from construction — and unlike every other lazy page it is built *eagerly* in `_init_pages()`, so this ran on every launch for every user regardless of whether the page was ever opened. Not an RSS leak (measured flat: +5 MB/hr, +7 MB/hr with 25 seeded unacked alerts, because `setRowCount(0)` lets Qt reclaim the per-row widgets) but a permanent CPU/IO cost of ~6 s of CPU and ~2,160 SQLite reads per hour: 0.33 s CPU per 3 min idle against a 0.03 s do-nothing control, 0.05 s after the fix
- `ui/pages/dhcp_lease_page.py` fired a lease scan at construction and kept a 300 s timer running on a never-opened page, spawning subprocesses and a `QThread` for a view the user had not asked for. Now 0 scans and no timers until first show, with the initial scan moved to a first-show-only call so opening the page still lands on populated leases rather than an empty state
- `ui/pages/network_map_page.py`: three independent defects — `_start_bw_worker()` built a fresh `BandwidthOverlayWorker` on every `showEvent()` but `_stop_bw_worker()` only dropped the Python reference, never `deleteLater()`'d it, so each discarded `QThread` survived as a permanent C++ child of the page (RULE-WIN8); `_on_bw_snapshot()` re-serialized the entire topology into a `runJavaScript()` call every 5 s whether or not traffic had changed; and `showEvent()` scheduled a `fit_view()` JS push on every single visit even with no new scan data
- `tests/test_connections_page.py` monkeypatched the `@pyqtSlot`-decorated `_refresh` on the *class*; once monkeypatch restored it, PyQt could no longer resolve the slot, so every later `ConnectionsPage()` in the same pytest process died with a `connect() failed` error. Test factories now override on a subclass instead

**Added**
- RULE-WIN18 and `tests/test_page_timer_lifecycle.py` — a runtime (not AST) guard that every page with a background timer starts it in `showEvent()` and stops it in `hideEvent()`. Runtime by necessity: `connections_page` started its timer *indirectly*, via `setChecked(True)` firing `toggled` into the start handler, which no realistic static check would follow. `hideEvent()` alone (RULE-WIN15) is not sufficient — a widget constructed but never shown never receives one
- `tools/page_isolation_soak.py` — page-pair memory isolation harness built during this investigation, plus `docs/spikes/idle-rss-leak-lazy-page-timers.md` documenting the three measurements that overturned the previous root-cause theory and auditing the remaining construction-time timers
- Full Documentation card on the Help & Shortcuts page, linking to the published docs site so a non-technical user can reach it from inside the app instead of only from README/GitHub

---

### v2.1.52

**Changed**
- README, docs site, and Microsoft Store listing now lead with the same plain-English positioning (device discovery, fault diagnosis, security audit) instead of three different pitches; added a "What it answers" table above Install, regrouped Features under the same Discover/Monitor/Diagnose/Report/Audit/Automate headings as the At-a-glance table, and filled out the Audit group to match the four capabilities the At-a-glance table already promised (OS detection, credential testing, TLS monitor, CVE lookup)
- Updated the README quality claim to the longest chaos run to date (15h, 31,372 interactions) and dropped the peak-RSS sentence, which cited a flat run while three later runs peaked 1,432-2,880 MB and made an open issue read as resolved; `docs/_config.yml` now publishes `docs/` via GitHub Pages, excluding `internal/` and `spikes/`

**Fixed**
- `ui/widgets/protocol_canvas.py`: `ProtocolCanvas` had no `hideEvent()`, so its 30fps `QTimer` kept ticking and repainting after navigating away from Protocol Visualizer or Lab Mode — the same RULE-WIN15 leak shape as the already-fixed Network Map and Live Bandwidth workers, and the top suspect from the wild-soak RSS bisect that localized the multi-release RSS regression to v2.1.32-v2.1.36

---

### v2.1.51

**Added**
- `modules/scan_guidance_audit.py` — a 7-invariant audit harness (dead CTA labels, CTA table parity, scan-state wiring, Scan Status card parity, security-audit queue termination, alert-guidance render truncation, grade-dimension gating) wired into `app.py --audit`, guarding against the alert/scan-wiring bug class that produced 5 consecutive one-off fix releases (v2.1.46–v2.1.50)

**Fixed**
- Devices table showed a blank Vendor/Risk column on every startup, before any scan ran — `_restore_cached_scan()` populated `_m1_table` from cached data without disabling live sorting first, so Qt's default column-0 sort indicator resorted rows mid-populate and scattered Vendor/Risk onto the wrong rows. The startup cache-restore path now guards against this the same way the live-scan path already did
- A window minimized while maximized and restored from the tray came back small and docked top-left instead of maximized — `AppHeaderMixin.show_main_window()` called `showNormal()` unconditionally on any minimized window, dropping the maximized state. Now checks `WindowMaximized` first
- The test suite was silently overwriting the developer's real saved window geometry on every run — three subprocess-isolated Dashboard tests (`_lazy_pages_child.py`, `_startup_minimised_child.py`, `_theme_switch_deferred_child.py`) called `dash.close()`, whose `closeEvent()` writes to the real repo-root `NetSentinel.ini`. All three now redirect `settings_path` to an isolated temp file, plus a session-scoped `conftest.py` backstop that snapshots/restores the real ini around the whole suite
- Resolved all 7 findings from the scan-guidance audit (Phase 2+3): Threat Intel now advances the Security Audit queue and reports scan state; 6 dead/wrong CTA targets fixed across `notif_alert_history.py` and a previously-undocumented duplicate table in `alert_drawer.py`; Home "Action needed" card no longer truncates guidance text at 50 chars; device-name resolution extended to IP-based lookup on all three alert render surfaces; port-sweep now distinguishes "unreachable" from "genuinely nothing open" and matches devices by MAC to survive DHCP lease reuse; CVE Tracker and DHCP Rogue Monitor now report scan state (Scan Status card reconciled 9→16 rows); security grade no longer counts CVE/TLS from store presence alone, gated on the scan registry instead

---

### v2.1.50

**Fixed**
- Device discovery could return zero devices with a blank Vendor column on some machines. `modules/network_environment.py::_widest_subnet()` picked scan scope by widest netmask without excluding link-local (`169.254.0.0/16`) adapters, so a disconnected Wi-Fi radio, Bluetooth PAN, or idle virtual NIC's APIPA `/16` beat the real LAN's narrower subnet, and `effective_scan_scope_cidr()` bounded the scan to a network with nothing on it — `partition_by_scope()` then classified every real ARP entry as out-of-scope (measured live: 0 in-scope devices before the fix, 15 after). A machine with only link-local addresses now fails open (unbounded scan) instead of silently scoping to nothing. The blank Vendor column was a downstream symptom, not a `lookup_vendor`/`mac_lookup`/`device_classifier` fault — `ui/scan_enrichment.py` now also fills Vendor/Device Type on mesh- and plugin-synthesized rows via the offline `mac_registry` lookup, and the header device count includes those synthesized rows

**Changed**
- Regenerated the `03_devices.png` / `04_app_traffic.png` Microsoft Store screenshots

---

### v2.1.49

**Fixed**
- App Traffic, Live Bandwidth, and Timeline rows showed a bare MAC address instead of a device's known name, even when `known_device` already had one. Added `ui/device_labels.py::DeviceLabelResolver` (fed label map -> `known_device` custom name/hostname/vendor -> offline OUI lookup -> MAC) and switched all three views to resolve names at render time instead of baking a label in at capture time, so a label map arriving later now corrects rows already on screen. Also fixed `AppTrafficPage` keying its snapshot history by display label (a renamed device grew a duplicate, MAC-keyed entry) and `AppTrafficWorker.set_label_map()` rebinding its own dict instead of updating the running `AppTrafficMonitor`, which silently discarded every label update issued after `start()`

- `modules/iot_baseline.py`: a device baselined during a quiet stretch could end up with an `avg_pps` of a few hundredths, so the pure ratio check behind `RATE_SPIKE` fired on a handful of stray packets — both values round to "0"/"0.0" at the alert's own display precision, producing a nonsensical alarm with no real signal behind it. Added `RATE_SPIKE_MIN_PPS` as an absolute floor `current_pps` must clear before the ratio check applies, so a genuine sustained burst against a near-zero baseline still fires but stray packets against it no longer do

**Changed**
- Made the documentation site publishable: excluded `docs/internal/` and `docs/spikes/` from the MkDocs build (previously compiled into `gh-pages` even though absent from `nav`), added 5 previously-orphaned pages to the nav (feature-reference, incident-patterns, hardware-plugins, plugin-authoring, chaos-testing), fixed 6 dead links including a `master`-branch `edit_uri` on a repo whose default branch is `main`, and added a `mkdocs build --strict` CI guard that fails the job if any internal/spikes page reaches the build output
- `.github/winget/NetSentinel.NetSentinel.locale.en-US.yaml`: rewrote the winget listing to lead with LAN scanning, diagnosis, and security audit instead of specific hardware models; consolidated vendor hardware into one bullet and added the ISP Accountability Report and Stability Logger, which were missing entirely
- Regenerated the Microsoft Store screenshot set (previous set was 23 releases stale); `tools/store_screenshots.py` now verifies each capture via breadcrumb match, content-uniformity check, and scan-idle wait, catching a silent-navigation defect where a no-op saved the previous page under the new page's filename
- Rewrote the Microsoft Partner Center listing copy (`assets/store/partner-center-listing.md`) to lead with device discovery, fault diagnosis, and security audit instead of specific vendor hardware, and states the Administrator/Npcap requirements up front; added `assets/store/check_listing_lengths.py` to validate every field against Partner Center's length limits before submission

---

### v2.1.48

**Fixed**
- Acknowledging an alert did not stick, from three independent causes found against a live DB holding 87 unacked alerts: `ui/pages/notif_alert_history.py` collapses rows by `(rule_name, host)` into "xN" entries but only ever wrote the group's representative id, so acking every visible row of 43 grouped rows left 44 alerts unacked; the bulk acknowledge action was effectively unreachable (labelled "Dismiss", with the bulk bar only appearing after a row was already selected and single-click opening the 320px drawer on every Ctrl/Shift-click, fighting the multi-select it needed); and `modules/alert_engine.py` deduped on cooldown alone, so a condition that stayed true re-alerted every 5 minutes forever regardless of acknowledgement — measured at 247 "Service Down" fires with a 5.0-minute median gap for a single host
- `modules/alert_engine.py`: acknowledging now places a per-`(rule, host)` hold — default 24 h, configurable under Notifications -> Configure — seeded from `alert_fired.acked_ts` via the new `MetricStore.get_recent_acks()` so holds survive a restart with no schema change; a resolution clears the hold, so a genuinely new occurrence still alerts
- Home page "Action needed" card reported "5 of N" with no total and no bulk action, so acknowledging the visible rows just promoted the next five within 30s; it now reports the real backlog and offers "Acknowledge all (N)" with an undo toast backed by the new `MetricStore.unacknowledge_alerts()`
- Alert History stretched the Rule column — a short fixed vocabulary in a very wide column that read as permanently empty — while never showing the alert message in the table at all; columns are now Time/Rule/Host/Message/Severity/Status with Message stretching
- The Home card's per-alert acknowledge button has shipped as an unlabelled empty box: an inline stylesheet MERGES with the global QSS rather than replacing it (RULE-QSS5), so the 22x18 button inherited `MAIN_STYLE`'s `QPushButton { padding: 5px 14px; }`, leaving -8px of label rect and eliding the check mark to nothing — measured at 0 ink pixels inside the border, byte-identical to `setText("")`, vs 11 with padding pinned
- `ui/widgets/alert_drawer.py` never stopped its parented `_EvidenceWorker` QThread; destroying a running QThread aborts the process natively (RULE-WIN4) — it killed a test run with exit 127 and no summary line
- The in-app "What's New" section shipped stale for two consecutive releases (v2.1.47 showed v2.1.46's bullets under a "What's New in v2.1.47" heading) because it is hand-written prose `bump_version.py` deliberately never rewrites, so nothing structural linked it to a release; `ui/help_tab.py` now hoists it to a `_WHATS_NEW_VERSION`/`_WHATS_NEW_ENTRIES` pair that `bump_version.py::_preflight_whats_new()` checks before the first file is written, and the heading renders from the constant so a bypassed gate degrades to stale-but-truthful rather than mislabelled (RULE-R1b)

**Changed**
- `tests/`: removed three definition-only module-level globals flagged by CodeQL `py/unused-global-variable`, found by pointing `tools/check_import_lint.py`'s unused-global scan at `tests/` (RULE-LINT6 normally scopes it to `modules`/`ui`/`workers`, which is why they reached GitHub) — internal tooling, no user-facing change

---

### v2.1.47

**Fixed**
- Security Audit -> Windows Shares (SMB) page: the Shares/Users tabs rendered unreadable dark-on-dark text in Midnight Pro because `ui/styles.py` had no global `QTabBar::tab` rule; also closed the same gap for `QPlainTextEdit` and `QDoubleSpinBox`, siblings of already-styled widget classes
- Menu separators (`QMenu::separator`) rendered from the native, non-theme-aware palette instead of the active theme across 15 of the 19 files that call `addSeparator()`

**Changed**
- `tools/run_test_suite.py` (RULE-GATE1): the commit-gate test runner now fails closed on three independent conditions — a real summary line, zero failure counts, and a clean exit code — so a mid-run crash or silent early exit can no longer be misread as a passing suite (internal tooling, no user-facing change)

**Added**
- `tests/test_qss_widget_coverage.py`, `tests/test_qss_derived_contrast.py`, `tests/test_qss_tab_styling.py` — regression coverage pinning theme colour rendering across every style-painted widget subcontrol the app uses (RULE-QSS4)

---

### v2.1.46

**Added**
- `modules/alert_audit.py` — pure-Python invariant self-test for the alert/notification pipeline, driven by `python app.py --audit-alerts` (13/13 invariants)
- `modules/alert_remediation.py` — canonical per-rule-type remediation text for all 25 `RULE_TYPES`, moved out of `ui/widgets/alert_drawer.py` so it is unit-testable and reusable
- `ui/pages/notif_routing_matrix.py` — collapsed-by-default per-rule x per-channel advanced routing matrix card on the Notifications page
- `docs/internal/vt-false-positive-runbook.md` — manual override procedure for a VirusTotal false-positive release flag

**Changed**
- `scripts/vt_scan.py` (RULE-REL1): the release VirusTotal gate no longer fails on any single engine's nonzero hit — it now classifies by combined malicious+suspicious hit count, surfacing `<=2` as a non-blocking "flagged" warning (with engine names) and only blocking the release when hits exceed that threshold
- `.github/workflows/release.yml`: the "Prepend security section" step now runs with `if: always()` so the VirusTotal verdict is never silently dropped from release notes when the scan step itself fails
- `scripts/update_release_body.py`: release notes now render the VirusTotal verdict status-aware instead of a bare link that looked identical regardless of outcome
- Settings -> Active Integrations dropped its three duplicate, non-functional "Send test" rows (Email/Webhook/Pushover) in favour of a single link to the real Notifications page config

**Fixed**
- `modules/notification_router.py`: desktop toast balloons and default-on channels were reaching users who never opted into notifications across 17 call sites plus 3 ungated tray balloons; all in-app toast delivery now routes exclusively through the router-gated callback
- 8 of 25 alert rule types had no remediation text; every rule type now resolves to actionable "how to fix" guidance
- HEALTHY-severity alerts now route resolution notifications while still respecting maintenance windows and per-device scope
- Notification channel secrets (SMTP, Pushover, Telegram, ntfy) now survive an app restart via the OS keychain restore path
- Removed the write-only `notif/any_rule_enabled` QSettings key that nothing ever read

---

### v2.1.45

**Added**
- `app.py`: `--gc-census` diagnostic mode (`NETSENTINEL_GC_CENSUS=1`) logs the top 30 live Python object counts by class name to `gc_census.log` every 60s, complementing `--tracemalloc` (RULE-TM1) with visibility into live QWidget/QObject wrapper counts that raw heap-byte tracing can't see
- `app.py` / `tools/monkey_test.py`: `--vmem-census` diagnostic mode buckets committed process memory by region type (Private/Mapped/Image) x protection via `VirtualQuery` every 60s — the native-memory counterpart to `--tracemalloc`/`--gc-census`, added because both Python-visible angles stayed flat while wild-soak RSS kept climbing; also adds `docs/spikes/wild-soak-rss-leak-investigation.md`, a full narrative write-up of the multi-session investigation

**Fixed**
- `modules/single_instance.py`: the single-instance guard's `QLocalServer` probe-then-listen dance had a TOCTOU race — a process that lost the race fell back to running as a fully independent second instance instead of exiting, letting repeated Start-menu/taskbar icon clicks open 5+ windows (worst on MS Store cold starts); replaced with an atomic `CreateMutexW` gate checked before `QApplication` is even constructed, with `QLocalServer` demoted to a best-effort "bring the existing window to front" signal sent after the mutex has already decided (RULE-WIN16)

---

### v2.1.44

**Fixed**
- `ui/pages/network_map_page.py`: the Traffic Overlay's Scapy `AsyncSniffer` worker (default-on the first time the page is shown) had no `hideEvent()`, so it kept pushing `runJavaScript()` updates into the embedded `QWebEngineView` every 5s for the rest of the app session after a single visit to the page — an unbounded ~46 KB/push leak in the `QtWebEngineProcess.exe` child process, invisible to `tools/monkey_test.py`'s RSS sampling (RULE-WIN15). `hideEvent()` now stops/resumes the worker across navigation, and `monkey_test.py`'s RSS sampling now sums child processes too (RULE-DBG4), closing the blind spot for this whole class of leak
- `ui/pages/live_bandwidth_page.py`: `IfaceBwPoller` started unconditionally in `__init__` with no `hideEvent()`, so its 1Hz poll + full matplotlib redraw kept running in the main process for the rest of the app session after a single visit (same RULE-WIN15 shape as the Network Map fix); now stopped on `hideEvent()` and resumed on `showEvent()`

---

### v2.1.43

**Fixed**
- `ui/header.py`: a native `SW_RESTORE` that bypasses Qt's own `showNormal()` (the chaos harness's focus-reclaim path, and some OS window-management flows) left the top-level QWidget's `isVisible()` stuck `False` even though the window was back on screen — Qt painted nothing and collapsed the accessibility tree to the 6 native-frame scaffolding controls; `changeEvent()` now calls `self.show()` on the minimized→restored edge whenever the widget is still marked hidden (RULE-WIN14)
- `ui/pages/history_page.py`: `_start_refresh_worker()` overwrote the previous `QThread` refresh worker on every page navigation without `deleteLater()`-ing it, leaking a worker per visit (~1.5 KB/navigation)
- `ui/nav/rail.py`: `_nav_rail_toggle()` rebuilt all 9 rail button icons (`QSvgRenderer`/`QPixmap`/`QPainter`/`QIcon` from scratch) on every toggle even though only one button's checked state actually changed; `setChecked()` now skips the icon rebuild when the value is unchanged
- `tools/monkey_test.py`: `_window_ok()` and `_focus_heartbeat()` both called `self._win.exists()`, a method `UIAWrapper` doesn't have, inside a broad except-and-continue — both silently no-op'd on every call, forcing a full window re-enumeration on each liveness check and leaving the proactive focus-reassertion thread dead since it was written; both now use a shared `_hwnd_still_ours()` (`IsWindow` + PID match)
- `tools/monkey_test.py`: minimizing the native-chrome window clears `WS_VISIBLE`, dropping it out of `Desktop(backend="uia").windows()` entirely rather than just failing the size check, so a minimized window falsely restarted the app under test (5 of 6 restarts in the 2026-07-23 wild-soak run); `_window_ok()` now falls back to the cached HWND plus `IsWindow`/PID/`IsIconic` to recognize "same window, just minimized"
- `tools/monkey_test.py`: the real-quit phase computed the titlebar-X click from a minimized window's `rectangle()`, which isn't its on-screen rect, so the click missed and shutdown was misreported as a 25s "shutdown hang"; the window is now restored before the close click

---

### v2.1.42

**Fixed**
- `ui/header.py`: the minimize button (and other header buttons) stopped responding after restoring the window from the system tray — `changeEvent()`'s native hit-test cache refresh ran mid-`showNormal()` while child widgets still reported `isVisible() == False`, writing an empty client-rect cache; `showEvent()` now unconditionally refreshes the cache once the window is genuinely visible again
- `ui/nav/builder.py` / `ui/scan_wiring.py` / `ui/tabs_analysis.py` / `ui/tabs_recon.py`: Cloud Metadata Probe, Private Endpoint Check, Recon Plugins, and Device Risk Score never called `_nav_set_scan_state()` (RULE-SS1), so their flyout dot stayed dark ("Never run") even after a genuine HIGH/FAIL finding — the Security Audit rail badge could read clean while a real finding sat unread on the page; all three scan-state slots (start/result/error) are now wired on each
- `ui/widgets/device_popover.py`: right-clicking a device row on a secondary monitor dragged the popover back onto the primary monitor because the cursor position was clamped against `primaryScreen().availableGeometry()` instead of `screenAt(global_pos)` — fixed at all five call sites
- `modules/dhcp_lease_scanner.py`: raised `AttributeError` instead of returning `[]` on platforms lacking the Windows-only `CREATE_NO_WINDOW` flag, because the `creationflags` value was built outside the module's own try/except fallback
- Arctic Clean contrast: fixed several near-invisible colours that skip the RULE-AH3 hex scan by using named-colour/`rgba()` literals — the speed-gauge tip dot, overview tile hover background and scrollbar handle, five topology legend proxy lines, and the device-popover alert badge foreground; `modules/network_benchmark.py`'s raw `#888` literal now routes through `modules/colours.py`
- `tests/conftest.py`: the full test suite was silently overwriting the developer's real saved theme setting to Arctic Clean — `apply_theme()` makes a real `QSettings` write, and per-test restores were skipped whenever a test failed mid-file; a new session-scoped autouse fixture snapshots and restores the real theme in a `finally` block regardless of suite outcome

---

### v2.1.41

**Fixed**
- `ui/system_tray.py`: right-clicking the tray icon a second time after the autostart query finished raised the same "wrapped C/C++ object ... has been deleted" crash previously fixed only in `settings_cards.py` — `_start_autostart_worker()`'s own separate copy of the pattern now tolerates the prior `AutostartWorker`'s C++ object already having been destroyed via `finished`->`deleteLater()`
- `ui/system_tray.py`: hovering the tray icon showed raw `<span style='color:...'>` HTML markup instead of styled text, because `QSystemTrayIcon.setToolTip()`'s native OS tooltip is plain-text-only and was wrapped in `safe_tooltip()`'s HTML `<span>` (meant for widget tooltips); also drops the "Grade: ?" segment when no scan has run yet instead of showing an unhelpful placeholder

---

### v2.1.40

**Fixed**
- `ui/pages/settings_cards.py`: toggling "Start NetSentinel automatically" a second time after the first query/set completed raised a "wrapped C/C++ object ... has been deleted" crash (reported from the Microsoft Store build) — `_start_autostart_worker()`'s re-entry guard now tolerates the prior `AutostartWorker`'s C++ object already having been destroyed via its own `finished`->`deleteLater()` wiring
- `ui/widgets/alert_drawer.py`: the alert drawer's action-button row (Acknowledge / Snooze / Network Logger / Fix this / Troubleshoot) rendered with clipped text because up to 5 buttons no longer fit one row in the fixed 320px drawer; the row now wraps to additional lines instead of clipping
- `ui/pages/inventory_page.py`: Current Devices on the Inventory Change History page was hard-capped at 200px regardless of window size while the change-history table below it took all the remaining space; the two now share a resizable splitter

---

### v2.1.39

**Changed**
- Feature Guide: promoted Protocol Visualizer and Lab Mode to the top of "Start here" and the recommended-pages list; removed the stale "New in this version" group (it was still pointing at window chrome from v2.1.30 and theme switching from v2.1.29 — nine releases out of date, and steering onboarding attention away from the higher-value tools)

**Fixed**
- Alert History tab got stuck showing skeleton-row placeholders when opened via the alert badge or other shortcuts, because the tab-index switch happened before the page's cross-fade transition had actually made it visible, so the visibility-gated refresh silently bailed and never retried; the two Alert History tables also now expand to fill the window instead of stopping at a fixed 200px height
- Dialog `.exec()` leak across 26 files (RULE-WIN8 general case): 47 call sites created a dialog with a parent but never called `deleteLater()`, so the parent's C++ side kept every dialog alive forever after the local Python variable went out of scope — the same leak previously fixed only for the Ctrl+K command palette. Measured ~521 KB retained per un-cleaned-up dialog, matching the RSS-growth pattern seen in the 2026-07-21 wild-chaos monkey run. New `ui/dialog_utils.py::run_dialog()` guarantees `deleteLater()` via try/finally, and `tests/test_dialog_leak_guard.py` is a new AST guard preventing bare `.exec()` calls from creeping back in
- Tooltips illegible in Arctic Clean theme (RULE-UX7): every `.setToolTip()` call rendered black-on-black because the QSS tooltip rule wasn't consistently applied. New `ui/styles.py::safe_tooltip()` forces readable text via inline HTML; all 220 tooltip call sites across `ui/` now route through it
- `gateway_mac` `None` crash (RULE-NET1): `_norm_mac()` raised an unhandled `AttributeError` when `gateway_mac` was legitimately `None` (before ARP resolution completes), preceding a confirmed wild-chaos `STATUS_STACK_BUFFER_OVERRUN` crash. Hardened `_norm_mac()` to tolerate `None`, and fixed the identical latent shape in `ui/plugin_page_mixin.py::_check_hw_autodetect()`

---

### v2.1.38

**Added**
- `modules/network_environment.py` — detects home/VPN/corporate/large-subnet networks and derives real scan scope (`scope_cidr`) and a per-network authorization fingerprint
- `modules/adaptive_timing.py` — derives probe timeouts from measured gateway RTT instead of a fixed home-LAN constant, so large/high-latency networks stop timing out prematurely
- `ui/widgets/environment_banner.py` plus a one-time pre-scan "Scan Anyway / Cancel" notice — warns before scanning an unfamiliar or large network
- `ui/scan_settings.py` — environment-aware scan defaults (cache-flush, scan scope, SYN rate cap, host exclusion list), all overridable in Settings → Network Scanning
- Real `n/total` scan progress and an honest watchdog that no longer falsely reports "took too long and was stopped" while a scan is still running on a large network
- Network Map now collapses subnets above 150 devices into one node per /24 (double-click to expand)
- 7-day hostname-resolution cache (`known_device.hostname_resolved_at`, schema v21) so repeat scans on large/VPN networks skip re-resolving unchanged hostnames
- Streaming device discovery — devices now appear in the scan table as soon as ARP identifies them, filling in hostname/vendor as resolution completes, instead of waiting for the whole scan to finish
- A new "Could not test" (`not_testable`) scan state, distinct from both "clean" and "error", across Port Scan (TCP/UDP), CVE Lookup, Threat Intel, TLS & Exposure, Login Test, OS Detection, and Full Device Discovery — the Security Overview grade and Device Risk Score now say "Insufficient data" instead of reporting a blocked probe as a clean result

**Changed**
- Cache flush before scanning now defaults on for home networks (unchanged) and off for VPN/corporate/large-subnet networks, overridable in Settings
- Active probing now asks for authorization on an unrecognized network: Port Scan (TCP/UDP) soft-caps its rate if declined, Login Test refuses to run at all (a login attempt has no safe "reduced" form)
- Scan scope is now bounded to the real local subnet width on non-home networks instead of assuming every network is a /24; out-of-scope devices are counted, never silently dropped

**Fixed**
- Onboarding coach mark losing its screen anchor and reappearing on every launch instead of staying dismissed
- `syn_scanner.py`: a stale placeholder variable silently dropped every genuinely-filtered (no-response) port from scan results
- `internet_exposure.py`: a failed WAN-IP lookup could still show the green "no exposed services" verdict instead of reporting the check couldn't run
- `risk_scorer.py`: a device with only the generic "Vendor risk (UNKNOWN)" placeholder finding showed "No significant risks detected" instead of "Insufficient data" when its actual scans were blocked
- `tls_checker.py`: an unreachable host's certificate check was silently dropped instead of being recorded as could-not-test
- `credentialed_scan.py`: an SSH connection failure (host unreachable) was indistinguishable from a genuine wrong-password result

---

### v2.1.37

**Added**
- Lab Mode: in-app Achievements panel replacing the "Download Badge (PNG)" export — a `QPainter`-rendered hexagon+shield medallion (earned/locked) plus a 4th panel showing all 10 exercise badges and per-certification (Network+/CCNA/Security+) objective coverage, with a completion toast linking straight to it (`modules/lab_achievements.py`, `ui/widgets/badge_medallion.py`, `ui/widgets/lab_scoreboard.py`)
- `modules/curriculum_map.py` — Qt-free curriculum loader shared by the objective badges and the new achievement math, replacing a duplicated loader that only `ui/` could import
- `modules/autostart.py` / `modules/startup_task.py` — Store-aware autostart backend using the WinRT StartupTask API on Store/MSIX builds instead of the HKCU Run key (not the sanctioned mechanism there, and previously produced a "lying checkbox"); `startup/start_minimised` is now a discoverable Settings checkbox

**Changed**
- Inventory Changes page now skips its 15s auto-refresh table rebuild while the page isn't the active nav tab, fixing unbounded RSS growth (507MB → 1.3GB+ over a 6h chaos soak) traced to off-screen `PulsingDot` animation churn

**Fixed**
- Saved window position/size is now clamped to a currently-connected screen before being restored (`_clamp_rect_to_screen()` in `ui/app_settings.py`), preventing the window landing off-screen or oversized after a monitor arrangement or resolution change
- Store/MSIX builds always started maximized regardless of the saved tray-only setting; tray-only launches now stay hidden correctly while still showing the tray icon
- `ui/nav/rail.py`'s `_SmoothProgressBar` crashed with a deleted-C++-object error on a second animation past 250ms because `set_smooth_value()` never cleared `self._anim` after the animation self-deleted
- 5 drifted/missing `data/curriculum_map.json` keys that silently dropped badges for those lab scenarios
- `NetSentinel.spec` was missing `ui.widgets.objective_badge` and `data/curriculum_map.json` from the bundle, which would have silently broken curriculum badges in the installed build

---

### v2.1.36

**Added**
- Lab Mode: animated canvas (`ui/widgets/lab_canvas_card.py`'s `LabCanvasCard`, embedding the Protocol Visualizer's `ProtocolCanvas` + `FrameAnatomyPanel`) behind `experimental/lab_visuals`; per-scenario completion and best-verdict tracking (`modules/lab_progress.py`, persisted via QSettings) with a completion badge and "N of 10 complete" strip on the picker, and earned objective badges on a PASS; cross-linked with the Protocol Visualizer via a dual Feature Guide listing, a dismissible Home nudge card, and a "See how {protocol} works" cross-sell on the result screen
- `ui/shutdown.py` — module-level, unit-testable shutdown drain that logs entry, per-worker stop/wait timings, and total elapsed to `netsentinel_shutdown.log`
- Chaos harness now drives the real quit path (clicks the titlebar X, the same route `_quit_app` takes) instead of ending on a tray-hide, so shutdown-path regressions are caught by future chaos runs

**Changed**
- `experimental/lazy_pages` graduated to permanent (flag removed) and expanded to `AppTrafficPage`/`ConnectionsPage`, cutting `Dashboard()` construction time ~13% (3.92s → ~3.40s measured)
- Theme switching: merged the Dashboard-level and application-level `setStyleSheet()` calls into one, removing a double whole-app re-polish that was the real cause of multi-second switch stalls; the theme swatch now shows a wait cursor and a completion toast and disables itself for the duration of a switch
- Shutdown: all workers are now signal-stopped concurrently against one shared 3-second deadline instead of serially with no overall bound (previously up to ~90s worst case); the dashboard's raw-socket/Npcap workers no longer use `terminate()`; process exit now uses `TerminateProcess` instead of `os._exit` to remove the remaining Store-build crash/hang exposure; the on-close database checkpoint is now passive (non-blocking)
- Header verdict badge is now clickable and routes to the specific page that raised the current severity (Devices, Rogue Bridge (STP), Broadcast Storm, WiFi Networks, or DNS & Stability) instead of being a dead end
- Alert History gained an "Unacknowledged only" filter so an unacked alert older than the widest history window (7d) is still reachable; `NEW_DEVICE`/`DEVICE_GONE` alerts now persist like their `IP_CHURN` sibling; a 5th status-bar pulse segment shows live unacked-alert count/severity
- Settings page no longer shows a false "unsaved changes" warning — every field already saved on change; replaced with a transient "Saved" confirmation

**Fixed**
- `ctypes` HANDLE-marshalling bug in `is_store_app()` (`modules/utils.py`) made Store-package detection silently return `False` on every machine since v2.1.33 — Store builds advertised a GitHub download and `winget upgrade`, neither of which a Store user can act on; both banners now correctly detect the package and link to the Store product page instead
- Startup white/black flash caused by a parentless `protovizNudgeCard` (Home page) briefly becoming its own top-level native-chrome window before being added to its layout (RULE-WIN7)
- Maximized-restore geometry correction racing Qt's first paint under CPU contention, which could flash the unpainted maximized backbuffer white/black on 2nd+ launches
- Low-contrast `FreshnessStrip` "Last scan"/"Next scan" labels on the nav bar (1.93:1 in Arctic Clean, now 6.58:1/7.44:1) and invisible `QSpinBox` up/down stepper glyphs
- `QSpinBox` +/- buttons unclickable app-wide under the real Windows 11 Qt style across 15 more call sites, plus residual text clipping; centralized in `style_spinbox()` with an AST test guarding every call site
- `QTimer`/table leak in skeleton loading rows when a scan never completed, which could later call `.stop()` on an already-deleted `QTimer` after CPython reused the table's `id()`
- Duplicated synchronous data-prune running on every startup on top of the async prune worker `app.py` already runs
- 3 open CodeQL alerts (two incomplete URL substring-sanitization checks, one unused import) and an import-and-import-from collision in `test_shutdown_drain.py`

---

### v2.1.35

**Added**
- `modules/metric_store_writes_batch.py` (`_BatchWritesMixin`) — `record_app_traffic_samples()` / `record_availability_cycle()` batch a whole write burst into one SQLite transaction; wired into `ui/tabs.py`'s app-traffic sample handler and `modules/availability_monitor.py::run_cycle`, cutting commits from 25→1 and 102→12 per cycle respectively
- Covering indexes `idx_known_device_last_seen` / `idx_grade_result_ts` (schema v20) for the known-device and grade-history queries
- `modules/suggestion_engine.py` — pure, unit-testable extraction of the Home page's "what to do next" suggestion logic from `ui/tabs_logger.py`, with 5 new rules: certificate-expiring-soon, trend-forecast-degrading, grade-regression, new-devices-since-last-visit, and an ARP/storm → Protocol Visualizer cross-sell; suggestions are now priority-sorted (high > medium > low) instead of insertion order

**Changed**
- `DeviceTracker.process_scan()` now reads `known_device` once per scan cycle instead of up to 5 times

**Fixed**
- `ui/native_chrome.py` / `ui/header.py`: opening Network Map's `QWebEngineView` forced Qt to destroy and recreate the top-level window handle, dropping the native-chrome subclass and permanently exposing Windows' real title bar above the custom header (with a "restart" flash a few seconds after startup) — the web view's container is now marked native ahead of time, and `AppHeaderMixin` reinstalls the chrome subclass on any future handle recreation as a safety net
- 24 more close/dismiss buttons across the app (toast, alert drawer, page header, overview tile, log hub, notification history, monitor state, diagnosis page, coach mark, quick check window, weekly report/usage insights cards, Ookla CLI banner, plugin hub) that could silently fail to paint their bare-glyph icon under native Windows text rendering — widens the v2.1.34 Home-page fix to the rest of the app
- Resolved two open CodeQL alerts: a cyclic import between `protocol_frames.py` and `protocol_animator.py`, and a URL substring-sanitization test assertion tightened to exact-equality

---

### v2.1.34

**Added**
- `ui/widgets/protocol_canvas.py`: cinematic rendering overhaul for the Protocol Visualizer — curved bezier packet paths with fading motion trails, arrival pulse rings, staggered broadcast rings, role glyphs, a backdrop dot-grid, a step-progress strip, and a 0.5x/1x/2x speed toggle
- `ui/widgets/frame_anatomy_panel.py` + `modules/protocol_frames.py`: collapsible Frame Anatomy inspector on the Protocol Visualizer — real layered Ethernet/IP/UDP/TCP and per-protocol payload breakdowns across all 10 scene builders, using real scan data where available
- `ui/widgets/protocol_storyboard.py`: "Copy image" / "Save PNG..." canvas export and a "Storyboard" filmstrip export (one panel per animation step) for the Protocol Visualizer, plus a right-click context menu exposing all three actions
- `modules/live_protocol_feed.py` + `workers/live_protocol_worker.py`: LIVE MODE for the Protocol Visualizer (ARP/DNS) — watch real captured traffic animate on the canvas as it happens, behind `experimental/protoviz_live` (default off), gated by the same admin/Npcap capability pattern as `LldpWorker`

**Changed**
- Protocol Visualizer now defers construction behind `experimental/lazy_pages` like the other 10 deferred pages, buffering fed scan-context so the first-ever visit in a session still shows current data instead of an empty state
- Restored `ProtocolCanvas`'s own built-in minimum height (240px) on the Protocol Viz page — the richer canvas visuals no longer feel cramped under the page's old 120px override
- Removed two dead widget modules (`ui/widgets/overview_tile_monitor.py`, `ui/widgets/scan_summary_sheet.py`) that were bundled into the shipped exe via `NetSentinel.spec` but never imported anywhere — shrinks the installed exe, no behaviour change
- Refreshed stale test-count figures in `README.md` and `docs/architecture.md` (suite had grown to 5,469 tests across 411 files; docs still read 5,243/398 and 5,291/405 respectively)

**Fixed**
- `ui/widgets/device_detail_pane.py`: device history drawer's close button (Network Map, Devices/Inventory) — a bare Unicode "x" glyph silently failed to paint on native Windows text rendering; replaced with a QPainter-painted icon via a shared `_wire_close_icon()` helper
- `modules/smb_enumerator.py`: guarded `subprocess.CREATE_NO_WINDOW` (Windows-only) behind a `getattr(..., 0)` fallback in `_net_view_shares`/`_net_exe_enum`, matching the existing pattern in `service_diagnostics_probes.py`
- `ui/pages/home_page.py`: three dismiss buttons (browser-dashboard strip, delta banner, post-scan sheet) rendered as invisible tofu (U+FFFD replacement character) on native Windows text rendering — the file's close-glyphs had been mojibake since v2.1.13; replaced with the same painted-icon pattern used for the device drawer close button

---

### v2.1.33

**Added**
- `ui/pages/protocol_viz_page.py`: clickable "Steps" list on the Protocol Visualizer — click any step to jump directly to it, with two-way sync between playback and the highlighted row (closes claims-audit F-48)
- 802.11 EAPOL frame classification in `workers/wifi_monitor_worker.py` (F-16)
- SNMP CPU/load polling in `modules/snmp_poller.py` (F-69)

**Changed**
- Network Map: mesh-only Wi-Fi clients that never answer ARP (e.g. the scanning PC itself) are now synthesized once in `NetworkMapPage.render()`, so the Classic and Interactive (Cytoscape) maps always agree on the device set
- Login Test now shows real last-update timestamps for credentialed scans instead of a placeholder (F-78)
- OS Detection reuses prior port-scan results instead of re-scanning (F-72)
- SMB share risk flags now require anonymous visibility, not just a non-hidden share name (F-88)
- Microsoft Store builds now point users at the Store's own update page instead of GitHub/`winget upgrade`, which is disallowed for Store installs
- `BACKLOG.md` retired — the four items left unbuilt (F-56, F-14, F-68, F-74) now carry "considered, deferred" notes directly in `docs/internal/claims-audit.md`

**Fixed**
- `ui/widgets/overview_tile.py`: dropped the unsupported QSS `cursor:default` property (Qt has no such property; it warned on every stylesheet apply) in favor of `setCursor()`
- `ui/live_graph.py`: stopped repeated `ax.legend()` / `set_tight_layout` stderr warnings by only calling `legend()` when a labelled artist exists and using explicit `subplots_adjust` margins
- Home page pending-alerts row label: a mixed f-string/non-f-string `themed_ss()` template left an unparseable QSS brace, logging "Could not parse stylesheet of object QLabel(...)" on every startup while restoring the last scan; guarded by `tests/test_themed_ss_callable_braces.py`

---

### v2.1.32

Shutdown-stability fix. No user-facing features or settings changed.

**Fixed**
- Always-on background monitors (`syslog` / `SNMP-trap` receivers, the passive SSDP/mDNS observer, and scheduled posture probes) are now stopped when the app quits, before the hard `os._exit(0)`. They were created in `app.py` but never registered with `Dashboard.closeEvent()`, so a raw-socket receiver could be mid `recvfrom()` during process teardown and crash with `STATUS_ACCESS_VIOLATION` — or hang — on exit
- `SnmpTrapWorker`/`SyslogWorker` now close their socket in `stop()` to interrupt the blocking read immediately, and `closeEvent` drains these workers without `terminate()` — calling `TerminateThread` on a thread inside a raw socket / Npcap call is what corrupted the teardown
- Removed the dead post-`app.exec()` cleanup block in `app.py` (unreachable because `closeEvent` hard-exits first); relocated the hardware-integration poll-worker `closedown()` into `closeEvent`

---

### v2.1.31

Documentation-accuracy release. No user-facing features or settings changed.

**Changed**
- Refreshed stale test-count figures in `README.md` and `docs/architecture.md` (suite had grown to 5,243 tests across 398 files; docs still read 4,890/344 and 5,109/370 respectively)
- Logged the 2026-07-13/14 overnight chaos soak in `project-vision.instructions.md` — 9,729 UIA interactions across mild/moderate/wild laps (1,291 / 3,397 / 5,041), zero crash-log growth, zero exceptions, flat peak RSS (674 → 775 → 750 MB)

---

### v2.1.30

Window and accessibility fixes. The headline is a long-standing UI Automation fault at startup: NetSentinel is now correctly readable by screen readers (Narrator, NVDA) from the moment it launches.

**Added**
- `ui/uia_warmup.py` — forces UIAutomationCore's one-time lazy init during startup, from a context where the COM call it makes is legal

**Changed**
- **Aero Snap, Snap Layouts, Win+arrow, drag-to-snap, shake and native edge-resize now work** — the custom header is drawn into a REAL Win32 window with only the frame *painting* suppressed (`WM_NCCALCSIZE`), instead of the frameless `WS_POPUP` Windows never considered snappable. This is now the default for every Windows user; the `experimental/native_chrome` flag is gone rather than merely defaulted on, so a stale stored `false` cannot keep anyone on the old window (`ui/native_chrome.py`)

**Fixed**
- Screen readers and other UI Automation clients could not attach cleanly at startup — the first `WM_GETOBJECT` the process answered raised `0x8001010d` (`RPC_E_CANTCALLOUT_ININPUTSYNCCALL`), because UIAutomationCore's one-time init needs an outgoing COM call and Windows always delivers that message inside an input-synchronous `SendMessage`
- The maximize button covered the taskbar instead of docking to the work area
- The window no longer starts a title-bar's height (~32px) below where it was left, leaving a strip of bare desktop above the header

---

### v2.1.29

Ships Instant Theme Switching — clicking a theme swatch in Settings now restyles the whole running app immediately, no restart required. Closes out the multi-phase live-theme-conversion project (all `ui/` files now read theme tokens live).

**Changed**
- `_on_theme` (`ui/pages/settings_cards.py`) now always applies the theme live via `apply_theme()` — removed the `experimental/live_theme_switch` QSettings flag and the legacy restart-required path
- Theme picker description now reads "Takes effect immediately" instead of "restart the app to apply"

**Fixed**
- 802.11 Monitor page (`ui/pages/wifi_monitor_page.py`) crashed on both "Start Monitoring" and "Stop Monitoring" — `_set_status()` was passed a resolved colour value instead of the expected theme-token name, raising `AttributeError`
- Resolved a CodeQL `py/unused-global-variable` alert in `ui/pages/log_source_panel.py` — added an explicit `__all__` so its cross-module constants/helpers (consumed only via `log_hub_page.py`'s import) are recognised as public

---

### v2.1.28

Stability and architecture-hygiene release — a batch of resource-leak, thread-safety, and data-correctness fixes, plus enforcement of the three-layer UI/data/module separation (ARCH RULE 1). No new features.

**Changed**
- Enforced the three-layer architecture boundary (ARCH RULE 1) — all UI writes to `MetricStore` now route through the module layer, `modules/settings_io.py` is PyQt-free, and the UI no longer imports `modules/alert_engine.py`

**Fixed**
- Closed leaked sockets, subprocesses, and child processes on error/timeout paths — across the discovery/enumeration modules, the STP/broadcast-storm scan, the DNS zone-transfer (AXFR) socket, and the Ookla CLI speed-test child
- Moved `netsh` firewall block/unblock calls off the GUI thread so a firewall action no longer stalls the UI (RULE 4)
- Stopped the vendor-lookup worker cooperatively instead of `terminate()`, and guarded against scan re-entrancy destroying in-flight workers
- Coalesced `HistoryPage` refresh requests so concurrent refresh workers no longer pile up
- Preserved `known_device.ip` on a vendor-only upsert and preserved unset fields on a partial `save_device_annotations` update, closing two silent data-loss paths
- Translated five raw worker-exception error slots into plain English (RULE-A2)
- Marked failed toast deliveries as `FAILED` rather than `DELIVERED`, logged previously-silenced snooze-registry failures, hardened notification strings, and fixed a scan status that could stay stuck on "Running"
- Dropped `NEW_OPEN_PORT` from the Security Audit acknowledge scope and routed audit dispatch through the `NavLabel` enum

---

### v2.1.27

Polish and stability release — sharpens the two built-in themes for contrast, fixes an intermittent startup COM-reentrancy fault, speeds up first paint, and repairs a CI gap that was silently hiding most of the test suite. No new features.

**Changed**
- Kept the theme lineup at two polished options (`Arctic Clean` light, `Midnight Pro` dark) and folded in the only measurable clarity wins from the experimental Sentinel palettes: `Arctic Clean` table headers deepened to indigo `#14205A` (white-on-header contrast 11.6→15.2:1) and `Midnight Pro`'s accent brightened to royal-blue `#3B82F6` (accent-on-card 4.32→4.63:1, now clears WCAG AA), with the full Midnight accent family (`SIDEBAR_SEL`, `BLUE`, `CHART_TITLE`, info/update-bar text) re-tinted to match
- Faster first paint — the Network Map's `WebEngine` view and the Threat Intel table now build lazily in `showEvent()` instead of during Dashboard construction; behind the opt-in `experimental/lazy_pages` flag, 10 leaf pages also defer construction until first shown
- APM instruction pipeline is now Claude-only — dropped the unused Copilot/Gemini targets and removed the generated `AGENTS.md`, `GEMINI.md`, and `.github/instructions/` outputs (dev tooling only)

**Fixed**
- Startup COM-reentrancy fault — the system-tray icon's `show()` and the remaining `Shell_NotifyIcon` call-outs are now deferred to `showEvent()` / guarded, stopping an intermittent `STATUS_ACCESS_VIOLATION` fault on some Windows machines (`ui/system_tray.py`, `ui/header.py`)
- CI was silently running only part of the test suite — a Dashboard test reaching `closeEvent()` → `os._exit(0)` terminated pytest early with a green exit; the offending Dashboard tests are now subprocess-isolated and `tests/test_suite_completes.py` guards against the regression, and the chaos-test focus guard was hardened to log and reclaim rather than skip
- `--tracemalloc` memory-soak launches again — tracemalloc now traces 1 frame and activates 3 s into the event loop instead of inline before `app.exec()`, so the window appears in ~11 s rather than timing out the soak harness (dev tooling only)

---

### v2.1.26

Internal tooling and dev-process release — consolidates monkey-test tooling into one budget-driven runner, closes a sleep/screensaver gap that could kill unattended chaos runs, repairs the APM instruction-compilation pipeline, and fixes a page-help popover that could get stuck open. No user-facing feature changes.

**Added**
- `logger/SPEC.md`, `logger/PLAN.md` — normative spec and phased build plan for a headless Raspberry Pi remote sensor logger feeding NetSentinel over MQTT (design-only, no code yet)
- `docs/chaos-testing.md` — documents the consolidated monkey-test workflow, linked from `docs/index.md` and `CONTRIBUTING.md`
- Memory-soak mode in `tools/run_all_monkey_tests.ps1` (`test.ps1 <hours> -Soak`) — after the first coverage cycle, runs one long-lived mild/moderate/wild process with `--tracemalloc` instead of restarting every few minutes, so slow memory leaks compound instead of resetting each cycle; `AI_REPORT.md` gains a Peak RSS column and embedded first/last tracemalloc snapshots

**Changed**
- Replaced 7 redundant `run_tests_*.bat`/smoke-test scripts with one budget-driven runner (`test.ps1 [1h|20h|blank]`) that cycles a coverage sweep plus 5 weighted chaos phases with rotating seeds and rewrites `AI_REPORT.md` after every phase
- Re-audited `docs/internal/future-features.md` against the current tree — moved 4 shipped items into a "Recently shipped" section, added Status notes to 10 partial items, corrected 2 factual errors

**Fixed**
- Page-help popover (`?` button) no longer gets stuck open after navigating to another page — `PageHeaderBar.hideEvent()` now auto-dismisses it; removed the unused "What can I do here?" tooltip-overlay feature (`ui/widgets/help_mode_overlay.py`)
- Chaos-test orchestrator no longer stalls indefinitely if the machine sleeps mid-run — `tools/test_setup.ps1` now holds `SetThreadExecutionState` for the entire run instead of relying on per-phase, admin-only `powercfg` calls that left every inter-phase gap unprotected
- APM governance pipeline: `netsentinel-apm.md` had the wrong filename suffix so its plan-first/stability rules silently produced zero generated output; restored as `session-workflow.instructions.md` and migrated 3 orphaned rule files (changelog, tests, pr-description) into the compiled pipeline

---

### v2.1.25

Internal maintainability release — an 8-part tech-debt backlog (P1–P8) drawn from a commit-history audit, closing the recurring bug classes the previous 90 commits kept re-fixing. No user-facing features or settings changed and behaviour is unchanged; all 4,875 tests pass (8 skipped). Each sprint shipped with its own ratchet test so the debt cannot silently regrow.

**Added**
- `ui/nav/labels.py` — a `NavLabel` registry giving every nav page label a single typed constant, replacing the raw string literals that were scattered across 23 files; `_nav_rail_go_to()` now logs a loud warning on an unknown label instead of silently doing nothing; guarded by `tests/test_nav_label_registry.py` (P1)
- `workers/base_worker.py` — a `BaseWorker(QThread)` base class with standard `result_ready`/`error`/`progress` signals, a templated `run()` that wraps an overridable `work()` in try/except, and a uniform `request_stop()`; 9 workers migrated onto it; guarded by `tests/test_base_worker.py` and `tests/test_worker_base_class.py` (P3)
- `tools/check_import_lint.py` — an import-hygiene gate (RULE-LINT5) catching CodeQL `py/import-and-import-from` and `py/cyclic-import`, neither of which ruff can detect; wired into `ci.yml` and the RULE-CI1 pre-push hook and guarded by `tests/test_import_lint.py` (P8)

**Changed**
- Converged all nav routing onto the `NavLabel` registry — migrated the four hand-maintained label copies (`_AUDIT_SCAN_LABELS`, `test_nav_completeness`, `discover_data.py`, and the nav builder) and the `navigate_to` wirings in `ui/tabs.py` onto the shared constants, so a page rename can no longer create a silent dead link (P1)
- De-forked `tools/systematic_test.py` — it now imports the blacklist / window-attach / click-guard machinery from `tools/monkey_test.py` (as the other chaos tools already did) instead of re-implementing it, so a safety fix lands once rather than needing to be applied in two places (P2)
- Consolidated shared network primitives into `modules/utils_net.py` — `tcp_probe()`, `get_arp_snapshot()`, and `parallel_map()` replace 14 hand-rolled socket probes, 5 ARP-table reads, 3 rogue subprocess pings, and 14 inline `ThreadPoolExecutor` fan-outs; guarded by `tests/test_utils_net_ratchet.py` (P4)
- Converged 11 duplicated private `_table()` factories onto `ui.tabs_helpers._table()`, resolving their drift (grid lines, resize mode, edit triggers) once so every page's tables behave identically; guarded by `tests/test_table_factory_consolidation.py` (P5)
- Added a QSS recipe layer to `ui/styles.py` (`qss_label`, `qss_muted_label`, `qss_frame`, `qss_chip`, `qss_dismiss_button`) and migrated the three heaviest inline-style files (`home_page.py`, `overview_tile.py`, `settings_cards.py`) onto it; RULE-QSS3, guarded by `tests/test_qss_recipe_adoption.py` (P6)
- Trimmed `ui/dashboard.py` by extracting its self-contained tab builders into `ui/tabs_monitors.py`, `ui/tabs_help.py`, and `ui/export_mixin.py`, and decomposed the ~300-line `_on_m1_result` in `ui/scan_wiring.py` into named single-responsibility steps (P7)
- Extended `tools/check_import_lint.py` with a cross-file unused-global-variable check (RULE-LINT6) and tightened ruff's `dummy-variable-rgx` in `pyproject.toml` to match CodeQL's narrower exemption — closing two blind spots where a dead module-level global or an underscore-prefixed dead local slipped past local linting
- Refreshed the line-count and test-count figures in `README.md` and `docs/architecture.md` (~136,000 lines of Python, 4,875 tests across 343 files)

**Fixed**
- Resolved 46 pre-existing CodeQL `py/import-and-import-from` alerts across ~40 test files, 3 bundled plugins (`asus_plugin.py`, `netgear_plugin.py`, `openwrt_plugin.py`), and `geo_map_page.py` (P8)
- Resolved 4 more open CodeQL alerts — a dead `_log` global (`network_logger.py`), a dead `_cb` local (`snmp_poller.py`), and two unused-public-export false-negatives (`dashboard.py` `_color_for_level`, `nav/labels.py` `KNOWN_LABELS`) — plus 4 additional dead locals surfaced by the tightened lint config (`app.py`, `ui/tabs.py`, `ui/widgets/overview_tile.py`, `tests/test_coach_marks.py`)

---

### v2.1.24

**Added**
- Per-device "Alert me if this device goes down" / "Stop alerting on this device" toggle in the Devices/Inventory context menu (`MetricStore.set_device_alert_opt_in()`, `known_device.alert_opt_in` — schema v19)
- "Unresolved Security Alerts" card on Security Overview — lists unacknowledged security-relevant alerts with an inline "✓ Acknowledge" button per row, reusing `MetricStore.acknowledge_alert()`

**Changed**
- Device-health alerts (`HOST_DOWN`, `RTT_THRESHOLD`, `FLAP`, `JITTER_HIGH`, `RTT_ANOMALY`, `IOT_BEHAVIOR`, `TREND_FORECAST`, `IP_CHURN`, `LOSS_THRESHOLD`, `HOST_DEGRADED`) now fire only for infrastructure-role devices or devices the user has explicitly opted in — previously every device seen in a scan (including guest phones and transient IoT devices) could trigger these; genuine security events (`NEW_DEVICE`, `ARP_SPOOF`, `ROGUE_DHCP`, `NEW_OPEN_PORT`, `NEW_CVE`, `NEW_EXPOSURE`, `CONFIG_DRIFT`, `CERT_EXPIRY`, `CERT_EXPIRED`) remain unaffected by opt-in
- Security Audit rail badge now counts only security-relevant unacked alerts (`SECURITY_RELEVANT_RULE_TYPES`) instead of every unacked alert, so the badge number matches the new Unresolved Security Alerts list on Security Overview
- `MetricStore.record_alert_fired()` now persists a stable `rule_type` column (schema v19); `get_unacked_alerts()` accepts a `rule_types` filter
- Refreshed the line-count and test-count figures in `README.md` and `docs/architecture.md` (~135,000 lines of Python, 4,800+ tests across 330+ files)

**Fixed**
- `speed_tester.py`: the speed-test server-list fetch now retries with backoff and falls back to a last-good cache on failure
- Eliminated a parentless-widget startup flash in `hub_card.py` (Configure button) and `rest_api_page.py` (external-access warning) — widgets are added to their layout before visibility is toggled (RULE-WIN7); guarded by new `tests/test_widget_visibility_order.py`
- Resolved 7 open CodeQL alerts (unused imports/globals, mixed returns)

**Security**
- Hardened the hardware-plugin AI prompts, the plugin template wizard, and 8 bundled plugins against prompt injection

---

### v2.1.23

**Added**
- `modules/lab_badge.py` — renders a Lab Mode completion badge PNG (hexagon/shield motif, scenario title, completion date); new "Download Badge (PNG)" button on the Lab Mode result panel alongside "Try Again"/"Export Report (HTML)"
- `modules/diagnostic_card.py::build_card_data_from_diagnosis()` — quiet "Share this result" strip on the "What's Wrong?" result panel with "Copy as image"/"Copy as Markdown" buttons, shown on every completed run
- `MetricStore.query_previous_grade()` — Network Grade tab now shows a "Your grade improved — share it" strip with "Copy as image"/"Copy as Markdown" buttons, but only on a genuine score improvement between the last two grade runs
- "Copy as Reddit post" and "Copy as email to ISP" buttons on the ISP Accountability Report, reusing `report_isp.generate_isp_complaint_text()` and the new `forum_export.build_isp_forum_markdown()`

**Fixed**
- `ui/styles.py`: added an `alpha()` helper and swept ~60 QSS sites that appended hex alpha as `{COLOR}22` — Qt parses 8-digit hex as `#AARRGGBB` (alpha-first), which scrambled those colours (mostly rendering invisible hover tints, and the Home "live challenge" banner as an opaque dark red); guarded by new `tests/test_qss_hex_alpha.py` (RULE-QSS2)
- `home_page.py`: the Home "live challenge" banner now renders as translucent amber via `AMBER_BG` instead of dark red
- `header.py`: the top-bar "▶ Scan" button now reads as a solid primary button at rest instead of being invisible until hover; the gear and time-range controls use a faint `alpha(WHITE, …)` hairline border so they no longer draw a harsh white box on the dark header bar in Arctic Clean
- `home_data_mixin.py`: the live-challenge banner now leads with the event's own wording (e.g. `New device detected`) instead of labelling every Network Logger event a "Connectivity issue"

---

### v2.1.22

**Added**
- `modules/report_sanitizer.py` — shared sanitizer for public sharing: aliases private IPs to stable `192.168.1.N` placeholders, strips MAC addresses/hostnames, and omits public IPs entirely; makes no network calls
- `modules/forum_export.py` — builds sanitized, forum-ready Markdown summaries for `DiagnosisPage` ("What's Wrong?") and `ServiceDiagnosticsPage` results; wired to new "Copy for Reddit/Discord" buttons on both pages
- `modules/topology_share.py` — renders a sanitized Network Map PNG independently of the on-screen view, so a new "Share (Sanitized PNG)" toolbar button on `NetworkMapPage` can never leak real IPs/MACs/hostnames
- `modules/service_escalation.py` — a `SERVICE_DOWN` heartbeat failure now triggers a background `DiagnosticEngine` probe and a follow-up notification classifying *why* the service is unreachable (filtered by a firewall/VPN/ISP vs. a genuine outage); new "Diagnose why (recommended)" sub-toggle under the `Service Down` alert rule
- `modules/proactive_digest.py` / `workers/proactive_probe_worker.py` — reusable due-check/day-tracking base (used by Morning Briefing) and a generic interval-loop `QThread` for future background probes
- `modules/scheduled_speed_test.py` and a new `BASELINE_DROP` `AlertRule` type — opt-in "Automatic Speed Tests" card on the Speed Test page (1h/3h/6h/12h/24h interval) fires a tray notification when download speed drops severely against your own rolling history, reusing `speed_drop_detector`'s verdict/copy
- `modules/digest_bullets.py` — Morning Briefing now summarizes overnight `SERVICE_DOWN` escalations and `BASELINE_DROP` speed trends, each gated on the corresponding feature's own opt-in state, capped at `MAX_BULLETS` with a "+N more" suffix
- Recurring daily "quiet hours" maintenance windows (`modules/maintenance_window.py`) — suppress scheduled speed tests and their notifications overnight without pausing the underlying heartbeat/monitoring data collection

**Changed**
- `MaintenanceWindowManager.record_suppression()` is now wired into `AlertEngine` via a new `set_suppression_recorder()` hook, so suppressed alerts actually appear in the maintenance suppression log
- `modules/alert_engine.py` maintenance-checker logic split into a new `_MaintenanceSuppressionMixin` (in `modules/alert_suppressor.py`) to stay under the 600-line module budget
- `modules/device_stability.py` and `modules/device_tracker.py` no longer call `MetricStore._execute_write()`/`_execute_read()` directly — all device inventory writes/reads (IP history, annotations, change-event audit trail, stability scoring, topology snapshots) now go through new public `MetricStore` methods; same for `modules/topology_snapshot.py` and the `/devices`/`/uptime` routes in `modules/rest_api.py`
- `modules/metric_store.py` split: device-inventory write methods (`record_ip_observation`, `upsert_known_device`, `record_device_state`, etc.) moved to new `modules/metric_store_writes_device.py` (`_DeviceWritesMixin`) to stay under the module LOC budget

**Fixed**
- Startup flash of a native OS-decorated window (title bar + min/max/close) for a fraction of a second: `ui/tabs_scan.py` (STP Capture / Broadcast Storm empty-state buttons), `ui/pages/home_page.py` (`setupCompleteCard`), and `ui/pages/log_source_panel.py` (Network Logger source-toggle buttons) were calling `.setVisible(...)` on a widget *before* it was added to its parent layout — Qt treats a still-parentless widget as an independent top-level window and gives it full native chrome. Fix: call `.setVisible(...)` only after `addWidget()`
- `device_ip_history.seen_count` no longer double-increments per scan: `ui/scan_wiring.py` was calling `record_ip_observation()` directly in the same handler where `DeviceTracker.process_scan()` (the intended single write path) also calls it, doubling `seen_count`/`scan_count` and skewing `ip_stability` every scan

---

### v2.1.21

**Added**
- `DiagnosticEngine.run_custom()` in `modules/service_diagnostics.py` — Service Diagnostics can now probe any typed hostname (e.g. `github.com`) via a "Custom host…" entry in the picker, not just the streaming/gaming catalog
- New `filtered` failure-layer classification: flags the ICMP-succeeds-but-TCP-fails signature of a firewall, VPN, or ISP silently blocking a connection, distinguishing it from a genuine `remote_outage`

**Changed**
- Navigation colour tokens extracted from hardcoded `rgba()` values into 8 named semantic tokens in `ui/styles.py` (`NAV_RAIL_HOVER_BG`, `NAV_RAIL_ACTIVE_BG`, `NAV_RAIL_FOCUS_BORDER`, `NAV_ITEM_HOVER_FG`, `NAV_ITEM_ACTIVE_FG`, `NAV_FLYOUT_FOCUS_BORDER`, `NAV_ITEM_PIN_HOVER_FG`, `CARD_BORDER`); Arctic Clean sidebar is now white chrome; `rail.py` `refresh_theme()` re-applies full QSS for live switching
- Badge/info-box/inline-warning/banner colours moved into per-theme palette dicts; Midnight Pro card background elevated to `#1C2128`; Arctic Clean canvas cooled to `#EEF2F7`

**Fixed**
- Dark-theme `BORDER` token (`rgba(255,255,255,0.08)`) crashed matplotlib (`ValueError: Invalid RGBA argument`) and silently rendered opaque black in `QColor`; new `CHART_SPINE` plain-hex token routes all non-QSS consumers (spines, edges, dividers, pens) safely
- Monitor resume banner and alert banners now render inside the content area only — both were inserted into the root `QVBoxLayout` and bled over the 48 px nav rail
- `setupCompleteCard` and `recurringIntroCard` now use semantic fill tokens (`GREEN_BG`, `INFO_BOX_BG`) instead of plain `BG_CARD`
- Arctic Clean active nav item text contrast raised from `#0078D4` (~3.7:1) to `#1F4E80` (~6.9:1, WCAG AA+)

---

### v2.1.20

**Added**
- `modules/scan_status_md.py` — renders the Security-Audit scan registry as a GitHub-flavoured Markdown table; "⧉ Copy as Markdown" button on the Security Overview `Scan Status` card copies a shareable status snapshot (tool, state, last-run age, finding) to the clipboard for tickets and email

**Changed**
- Theme lineup consolidated to two polished themes — `Arctic Clean` (light, cohesive cool-slate chrome) and `Midnight Pro` (dark); `Obsidian Neon` and `Abyss` removed. A saved theme that no longer exists falls back to `Midnight Pro` on next launch
- `ui/styles.py`: badge, info-box, inline-warning and IP-calculator cell colours are now theme-aware (moved into the per-theme palette dicts) instead of being baked for a single theme — fixes low-contrast "bar same as background" rendering on the non-design theme
- `Arctic Clean`: sidebar softened from near-black to a cohesive cool slate; primary accent refined from royal blue to slate blue (`#2C6CB0`)
- Monitor resume banner restyled to a neutral surface with a crisp green left accent (was a muddy translucent fill); dismiss `×` and "Stop all" now use visible neutral tokens
- New theme-aware `INPUT_BORDER` token raises form-field border contrast; "Forget Saved Password" recoloured to a destructive red treatment (amber reserved for warnings/stale state); health status card uses a crisp neutral border with a coloured left accent
- `tests/test_theme_consistency.py` extended with a WCAG-AA contrast gate over badge/info-box/inline-warning/banner foreground-on-background pairs and the input-border token, locking theme quality against regression
- Consolidated the APM governance layer (dedupe, de-rot, prune); hardened the chaos-test harness and pinned `wingetcreate`
- `ruff` requirement bumped to `>=0.15.20`

**Fixed**
- Credential loading repaired in 8 bundled hardware plugins
- `protocol_animator` and report charts now use embedded `Figure`/`Line2D` instead of the pyplot state machine
- Restore window focus after dismissing UI banners and cards
- Resolved 4 CodeQL `py/import-and-import-from` alerts in test files
- Untracked `NetSentinel.ini` temp file; ignore `NetSentinel.ini.*`

---

### v2.1.19

**Changed**
- `.claude/skills/check.md` — new session-start health-snapshot skill (`/check`)
- `.claude/skills/triage.md` — new bug triage skill (`/triage`) writes structured records to `.triage/`
- `.claude/skills/debug.md` — added Phase 6 "Improve" section: after every fix, evaluate whether a new `RULE-*` should be written while the mechanism is fresh

---

### v2.1.18

**Added**
- `modules/device_types.py` — canonical device-type label constants (`TYPE_SMART_PLUG`, `TYPE_SMART_THERMOSTAT`, `TYPE_SMART_BULB`, Matter); import from here, never hardcode strings (P1-1–P1-4)

**Fixed**
- Nest vendor regex no longer collides with generic Nest thermostats; wearable dead-code path removed (P0-1, P0-2)

---

### v2.1.17

**Fixed**
- Monitor resume bar now uses informational blue styling instead of amber/warning — resuming a monitor from the previous session is expected behaviour, not a caution event
- "Action needed" card on Home page no longer appears for offline devices; card is now reserved for genuine unacknowledged user-configured alerts only

---

### v2.1.16

**Added**
- `modules/protocol_animator_extra.py` — five additional scene builders (OSPF Hello/LSA, NAT translation, VLAN 802.1Q, TLS 1.3 handshake, ICMP traceroute); Protocol Visualizer expanded from 5 to 10 protocols with a 2-row button grid
- Security Overview Scan Center card — per-audit verdict, last-run timestamp, and staleness timer; scan registry persists results across restarts
- Scan Status tile on the Overview page with live verdict chips for all 5 audit categories
- Last Run chips on the Security Overview header row for at-a-glance audit freshness

**Fixed**
- Security Overview "Run Audit" button now navigates to the correct audit page (was running silently in background with no visible feedback)
- Verdict strings wired into all 5 Scan Status card rows (rows previously showed blank verdict)

---

### v2.1.15

**Added**
- `ui/widgets/inventory_dialogs.py` — `_DeviceLabelDialog`, `_TypeOverrideDialog`, `_ScanCompareDialog`, `_SegmentEditorDialog` extracted from `inventory_page.py` (Sprint 11)
- Settings page category chip bar (`All | Appearance | Monitoring | Alerts | Integrations | Advanced`) with `QSettings("settings/last_category")` persistence
- `ui/guided_tour.py` — 5-step first-run guided tour using `tour/v2_done` key; auto-starts on first launch, restartable from Settings → Advanced
- `ui/widgets/scan_radar_widget.py` — phosphor-green radar sweep animation on Home page during scan wait state (Sprint 6)
- `modules/alert_engine_checks.py` — `_AlertChecksMixin` split from `alert_engine.py` for cert/service check evaluation (file budget relief, Sprint 2)
- Empty state cards with inline "Run Scan" CTA on 8 pages: Connections, CVE, DHCP Lease, DNS Zone, Geo Map, Security Overview, Threat Intel, Uptime (Sprint 5, RULE-UX5)
- Right-click context menus on all 19 scan result tables with "Copy" and "How to Fix" actions (Sprint 4, RULE-UX3)
- Loading states and skeleton placeholders on scan-dependent pages (Sprint 7, RULE-UX2)
- Radar sweep and scan progress bar moved inline into Home page action bar (replaces separate widget)
- RULE-T2 worker lifecycle tests for 22 workers; REST API security tests (`test_rest_api_security.py`)
- Behavioral integration tests for 18 additional pages (`BaselinePage`, `CertPage`, `DhcpLeasePage`, `DnsZonePage`, `GeoMapPage`, `HomeAutomationPage`, `IpCalculatorPage`, `LabModePage`, `LiveBandwidthPage`, `MaintenancePage`, `MonitorOverviewPage`, `MqttPage`, `NetworkDocPage`, `ProtocolVizPage`, `SnmpTrapPage`, `SyslogPage`, `TimelinePage`, `TrendPage`)

**Fixed**
- Devices table blank after scan — `DeviceInfo.get()` was eagerly evaluated before data arrived; now lazy
- Three Inventory scan bugs: vendor not persisted after enrichment, mesh enrichment overwriting live data, blank cells on re-scan
- Scan wiped Devices table for ~10 s on every scan — previous table data now preserved during scan and replaced atomically on completion
- Discovered Devices showing only raw IPs after restart — `_m1_table` now seeded from network map cache on startup
- Redundant left sidebar removed from Settings page; chip bar is now the sole category navigator
- Parented `QTimer(self)` replaces all unparented `QTimer.singleShot` calls in widget classes (RULE-WIN5)
- Removed `__import__` abuse in plugin system; bare `except` blocks annotated with RULE-LINT2 comments
- Chaos foreground claim now asserted before chaos iterations begin, preventing first-iteration miss

---

### v2.1.14

**Fixed**
- `ui/command_palette.py`: `hideEvent` now calls `parent().activateWindow()` so closing the palette returns focus to the main window instead of falling through to the Windows Desktop
- `ui/pages/hardware_integration_page.py`: re-entry guards (`_browse_active`, `_register_active` flags) on `_on_browse` and `_register_plugin` prevent duplicate file/credential dialogs from rapid clicks
- `tools/monkey_test.py`: added RULE-LINT2 inline comment to bare `pass` in `except` block

---

### v2.1.13

**Fixed**
- Monitor resume bar dismiss button (✕) now uses amber accent colour instead of `TEXT_SECONDARY`, making it visible across all three themes

---

### v2.1.12

**Added**
- `ui/perf_audit.py` — `warn_if_nav_slow()` nav timing warnings and `profile_page_init()` cProfile wrapper for page-init instrumentation
- `ui/widgets/feedback_dialog.py` — local in-app feedback dialog; writes timestamped entries to `feedback.log` with no network calls; accessible via Ctrl+K "Give Feedback"
- `STATUS_ICON_OK/WARN/CRIT/UNKNOWN` shape constants in `ui/styles.py`; applied in service heartbeat, uptime, and monitor verdict displays so status is not conveyed by colour alone
- Focus rings (`QPushButton:focus` CSS) on activity-rail buttons and flyout items for keyboard navigation
- `tests/test_status_icons.py`, `tests/test_keyboard_nav.py`, `tests/test_empty_state_audit.py`, `tests/test_loading_state_audit.py`, `tests/test_theme_consistency.py`, `tests/test_feedback_dialog.py`, `tests/test_perf_audit.py` — UX audit test suite

**Fixed**
- Stripped UTF-8 BOM from `ui/nav/rail.py` that caused silent `SyntaxError` in `ast.parse`-based test checks
- `test_no_duplicate_methods.py` now correctly exempts `@pyqtProperty` getter/setter pairs from the duplicate-method check

---

### v2.1.11

**Added**
- `modules/cdn_ranges.py` — static CDN/streaming-provider IP range classifier (Netflix/YouTube/Twitch/Disney+) for App Traffic device drill-downs
- `modules/traffic_insights.py` — household usage narrative, ISP plan utilization, and QoS overlap recommendation builders
- `modules/service_bandwidth_overlay.py` — bandwidth-sharing context note for Service Diagnostics
- `ui/widgets/usage_insights_card.py` — home page "Usage insights" card (weekly category breakdown, plan utilization, dismissible QoS suggestion)
- `app_traffic_sample` table (schema v17) persists App Traffic history; new "Last 24 Hours by Category" chart on the App Traffic page with click-to-drill-down by device and CDN
- "Internet Plan" settings card — optional monthly data cap feeding plan utilization on the home page

---

### v2.1.10

**Added**
- Persistent device map: after each scan, pinned and static-candidate offline devices (infrastructure roles, IP-stable seen 3+ times) are appended to the Inventory snapshot with freshness state `pinned`, `cached` (<24 h), or `stale` (<7 d); implemented in `ScanResultMixin._merge_scan_with_persistent()` (`ui/scan_wiring.py`)
- "Hide offline" toggle in the Current Devices card header hides `cached`/`stale` rows without discarding the persistent map; resets on navigation

**Fixed**
- `ui/scan_wiring.py`: `_store_ref` used before assignment in `_on_m1_result` inventory block; replaced with `_inv_store` to fix silent `UnboundLocalError` that prevented segment detection from running

---

### v2.1.9

**Fixed**
- `modules/topology_cytoscape.py`: removed re-export block that created a cyclic import with `topology_cytoscape_html`
- `modules/topology_cytoscape_html.py`: promoted lazy `build_cytoscape_elements` imports to module-level now that the cycle is broken
- `tests/test_topology_cytoscape_html.py`: unified import form to `from modules import topology_cytoscape_html` to resolve CodeQL `py/import-and-import-from`

---

### v2.1.8

**Changed**
- Overview tiles: staleness callout shown when data is >24 h old ("Data from X days ago — rescan?" in amber); 30 min+ shown in amber, 2 h+ in red
- Notifications page: split into "Configure" tab (channel cards, alert rules, dependency tree) and "Alert History" tab; switching to history auto-refreshes the log
- Alert history: storm banner appears when ≥5 alerts from the same /24 subnet arrive within 60 s, with a direct link to the dependency tree card
- Auto-resume: monitors (ARP Watch, Live Bandwidth, Scheduled Scans) that were running on last close are restarted on the next launch with an opt-out amber banner

**Fixed**
- `ui/nav/builder.py`: removed invalid `_nav_add_subgroup()` calls in `_build_pro_nav()` that crashed the app with `KeyError: -1`

---

### v2.1.7

**Added**
- `modules/topology_cytoscape_html.py` — HTML/JS page template builder for Cytoscape map split from `topology_cytoscape.py`
- `ui/pages/notif_dep_card.py` — `_NotifDepMixin`: alert dependency tree card; parent–child alert suppression with `_AddDepDialog`; QSettings persistence
- `ui/widgets/alert_drawer.py`: inline acknowledge form with name/comment fields; ack info badge shown on already-acknowledged alerts
- `ui/pages/network_map_page.py`: "Lock Layout" toggle — freezes node positions so re-scans update data without resetting the Cytoscape layout; incremental `window.updateTopology()` used after first load to prevent positional drift

**Fixed**
- `modules/topology_cytoscape.py`: `build_elements_for_update()` exported for incremental topology refreshes without full HTML reload

---

### v2.1.6

**Added**
- `modules/snmp_poller.py`: SNMP interface error metrics — `ifInErrors`/`ifOutErrors` polled per interface; stored in MetricStore and surfaced in SNMP Device Info page

**Fixed**
- Startup cache restore — Network Map and topology widget now render from MetricStore cache on startup without requiring a rescan
- Interactive Network Map blank after scan — Cytoscape.js JS error when master mesh node was referenced as a parent
- Classic and Interactive topology satellite assignments now match the Devices table

---

### v2.1.5

**Fixed**
- All matplotlib chart backgrounds now use `ui/styles.py` tokens
- `QTimer.singleShot` calls replaced with parented `QTimer(self)` instances across widget classes
- `app.py` wiring refactor — always-on worker signals connected after `Dashboard` construction
- Network Map interactive view: hierarchical top-down Cytoscape.js layout and LLDP hint + WebEngine fallback polish

---

### v2.1.4

**Added**
- `modules/lldp_scanner.py` — LLDP/CDP neighbor scanner; passive sniff + active frame mode; raw TLV parser; `LldpNeighbor` dataclass
- `workers/lldp_worker.py` — `LldpWorker` QThread; 15-second sniff in 3-second slices; emits `result_ready(list[LldpNeighbor])`; no-op when not admin
- `modules/topology_snapshot.py` — `TopologySnapshot`, `TopologyDiff`; save/load/diff topology state; change detection for new/removed/moved devices
- `ui/topology_widget.py`: LLDP overlay layer, topology diff overlay, zoom controls, node click → `DeviceDrawer`, health overlays on edges
- `ui/scan_wiring.py`: `_on_lldp_result()` slot wired into `_on_m1_result()` to auto-launch LLDP scan after every device discovery
- `tests/test_lldp_scanner.py` — 11 tests covering import, dataclass, TLV parsing, mocked sniff, and worker lifecycle
- `tests/test_topology_snapshot.py` — tests for `TopologySnapshot` save/load/diff

**Changed**
- `modules/topology_layout.py`: layout keyed on scan-derived `compute_scan_id()` hash so saved positions survive interface changes without poisoning unrelated scans
- Topology map segment pill colours now reflect `NetworkSegment.colour` from `modules/network_segments.py`

---

### v2.1.3

**Added**
- MetricStore schema v13: `device_classification_overrides` table — user-set type overrides survive all enrichment re-runs permanently
- `modules/device_classifier.py`: `get_all_device_types()` — sorted list of every valid device type label for UI dropdowns
- `inventory_page.py`: `_TypeOverrideDialog` — right-click "Override Device Type…" on any device; type combobox with Set/Clear/Cancel
- `inventory_page.py`: confidence indicator prefix in Type column (★ user override, ● high ≥70%, ◑ medium 30–70%, ○ low <30%)
- `inventory_page.py`: Classification section in device detail drawer — current type, override badge, confidence level, evidence list, Clear Override button
- `ui/scan_enrichment.py`: override guard in `_apply_dhcp_fingerprints()` and `_on_passive_observation()` — user-set overrides block all automatic enrichment upgrades
- `tests/test_device_classifier.py`: 5 new tests for `get_all_device_types()`

---

### v2.1.2

**Added**
- `modules/network_segments.py` — `NetworkSegment` dataclass, `auto_detect_segments()`, `classify_device_segment()`, `merge_segments()`; groups scan devices into colour-coded /24 subnets
- MetricStore schema v11: `network_segments` table (CIDR unique, `auto_created` flag, user-editable name/colour)
- `inventory_page.py`: colour-coded segment pill bar above the device table with multi-select filter; Segment `●` column; `_SegmentEditorDialog` for right-click segment editing
- `ui/scan_wiring.py`: segments auto-detected and persisted after every full scan; stored user-defined segments win over auto-detected ones on CIDR conflict
- `tests/test_network_segments.py`: 15 tests covering detection, classification, merge logic, and scaling guard

---

### v2.1.1

**Fixed**
- `modules/rogue_device.py`: proxy-ARP deduplication — IPs sharing the gateway MAC are collected in `proxy_arp_ips` and excluded from device results so the gateway never appears twice
- `modules/rogue_device.py`: gateway device always classified as `Router / Gateway` via `is_gateway` parameter, chip-OUI heuristic, and consumer-hostname sanity check
- `ui/scan_enrichment.py`: gateway hostname guard in plugin enrichment loop — plugin client entries whose IP matches the gateway are skipped
- `ui/scan_enrichment.py`: gateway MAC filtered from `_plugin_enrichments` so the router's own MAC never appears as a client device
- `ui/scan_enrichment.py`: IP-keyed hostname sync skips the gateway `DeviceInfo` object to prevent the mesh/table-cell sync from overwriting the gateway hostname
- `ui/scan_enrichment.py`: post-enrichment device-type cell sync writes `DeviceInfo.device_type` back to the Devices table for all devices with a known type
- `tests/test_scan_enrichment.py`: regression test for shared-MAC (proxy-ARP) sync

---

### v2.1.0

**Added**
- `modules/service_mapper.py` — device_type/vendor → `ServiceInfo` list mapping engine; feeds Service Diagnostics and Service Heartbeat
- `modules/service_diagnostics.py` — `DiagnosticEngine` with service catalog (Netflix, YouTube, Steam, Xbox, PS5, Disney+, Twitch, Spotify) and failure-layer classification
- `modules/service_diagnostics_probes.py` — low-level DNS/TCP/HTTPS/ICMP/traceroute probes used by `DiagnosticEngine`
- `workers/service_diagnostics_worker.py` — `ServiceDiagnosticsWorker` QThread wrapping `DiagnosticEngine.run()`
- `ui/pages/service_diagnostics_page.py` — Service Diagnostics page in the Monitor section; service picker combobox, traceroute toggle, live probe results with per-layer verdict cards
- `DiagnosisPage`: "A service is unreachable" symptom tile — runs `ServiceDiagnosticsWorker`, translates `failure_layer` into a synthetic finding card with plain-English remediation steps
- `ServicePage`: "Diagnose →" right-click context menu item — maps the selected service host to a `SERVICE_CATALOG` entry and navigates to `ServiceDiagnosticsPage` with that service pre-selected
- `ServiceDiagnosticsPage.set_service(id)` — public method to pre-select a service programmatically and focus the Run button
- `tests/test_sprint5_integration.py` — 22 tests covering layer translation, CTA map, `_find_service_id()`, widget state, and `set_service()` pre-selection

**Fixed**
- `ui/scan_enrichment.py`: vendor/type enrichment now populates on first scan — async OUI lookup for Unknown devices without requiring a re-scan
- `modules/service_diagnostics_probes.py`: IPv6 address cast to `str` before assignment; `CREATE_NO_WINDOW` guarded with `getattr` for non-Windows platforms; traceroute reach-check now correctly references `result.host`

---

### v2.0.1

**Fixed**
- Sorting any table column no longer crashes with `TypeError` — PyQt6 `Qt.SortOrder` enum now correctly accessed via `.value` before storing to `QSettings`
- `setTextAlignment()` calls in `dhcp_lease_page`, `dns_zone_page`, and `threat_intel_page` now pass the `Qt.AlignmentFlag` enum directly instead of wrapping in `int()`
- All tables using the shared `_table()` helper now auto-size columns to content (`ResizeToContents`) instead of a fixed 120 px default; last column stretches to fill available space
- Network Grade table columns (Dimension, Grade, Your Value, Ideal, Verdict) no longer truncate text

---

### v2.0.0

**Added**
- `packaging/AppxManifest.xml`: declared `windows.startupTask` (uap5, disabled by default) — enables user-controlled auto-start via Settings → Apps → Startup for Microsoft Store builds
- `app.py`: `--startup-logger` flag — starts the app minimised to the system tray and auto-starts the Network Logger; fired by the Windows startup task when the user opts in

**Changed**
- `ui/system_tray.py`: "Launch at Startup" registry entry now registers `--startup-logger` instead of `--minimised`, so enabling auto-start also begins background logging
- `ui/pages/settings_cards.py`: startup checkbox label updated to reflect that auto-start runs as a background logger

---

### v1.9.x

Development sprint versions (v1.9.48 – v1.9.99). See [git commit history](https://github.com/ossianericson/netsentinel/commits/main) for details.

**Highlights**
- PyInstaller single-exe packaging, Windows Installer (Inno Setup), WinGet distribution
- Plugin ecosystem with `.nspkg` format, signed plugins, multi-instance hardware Hub cards
- CodeQL security hardening and 4,100+ automated tests
- Monkey/chaos tester: 10,001 UIA interactions across 62 pages, zero crashes
- Microsoft Store certification build
