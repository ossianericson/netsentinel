# Shot list: README, Store and the GIF

Written 2026-12-22 for v2.9.0. Captions: `assets/store/partner-center-listing.md`.

**State: all taken for v2.9.4 on 2026-12-27/28.** The ten Store pictures are in `store_screenshots/v2.9.4/` (upload
them by hand), the GIF and the three stills in `assets/screenshots/`. They show the real app in an
invented home of 19 devices, so no real name, address or Wi-Fi network is in them. Different from the list below:

- 125 % scaling. Below about 893 px of window height a finished What's Wrong? loses its Connection watch bars
- Shot 4 shows Log Sources (analysis and outage table), not Activity Log
- The README map is a crop of shot 3. The sanitized export was not usable: labels overlap and most lines are missing
- The ISP report still shows the outage log and the diagnosis, not the top of the report
- The one-minute watch in the GIF is sped up, and the GIF says so

## First: what may not be visible

The pictures in the README and the Store set of 2026-12-09 (removed from the repo, maybe still in the Store listing) show **first names in device names, full MAC
addresses, and the real network layout**; `hero.gif` shows the remote addresses the PC was connected to.
New pictures should not. Before capturing:

- [ ] Rename devices that carry a person's name (right-click in **Devices**): "Phone 1", "Tablet", "Living room TV"
- [ ] The same for mesh points: "Kitchen", "Office"
- [ ] Drag the MAC column narrow, so that only the first half shows
- [ ] Close the browser and chat apps, so that **Active Connections** is short. Better: leave that page out
- [ ] **Speed Test**: the provider's name and city are visible. Fine if you accept it; choose a server elsewhere if not
- [ ] For the README map, use **Network Map → Share (Sanitized PNG)**, which removes names and addresses itself
- [ ] Look at every picture at 100 % before it goes in. A picture on GitHub stays in the history

## State of the app

- v2.9.0 build, Windows, dark theme (Midnight Pro, the default), 100 % scaling, window 2048 × 1152 (the capture script sets it)
- One full scan, one port scan and a Security audit finished; Network Logger running for a day or more
- No banner, toast or tip open; side-menu panel closed; no "Action needed" for localhost (it is in today's GIF)
- Idle: no "scanning" text in the status bar. The script waits for this

## Store: ten pictures

`python tools/store_screenshots.py` takes them in upload order. One page again: `--page 02_devices`.

| # | Page | Show | Avoid |
|---|---|---|---|
| 1 | What's Wrong? | A finished diagnosis with one clear finding and the Connection watch bars. Best on a day with a real fault, or with the modem cable out for a minute | An empty symptom list; the light theme used in the last set |
| 2 | Devices | 15-20 devices, grouped, mostly CLEAN, one LOW or MEDIUM with its sentence readable | Red rows that are not real; "Unknown" in every row |
| 3 | Network Map | Hierarchy + **Fit**, set by hand first | Overlapping labels; traffic overlay |
| 4 | Network Logger | Activity Log with a day of data and at least one dropout | "Not logging" sources |
| 5 | Home | Health ring with a grade, this week's summary, one next step | "Setup complete" card; a failing speed-test banner |
| 6 | Security Overview | Port scan, CVE, TLS and exposure done; a grade | Rows of "Never run" (eight in the last set) |
| 7 | WiFi Networks | Your network marked, some neighbours, the channel column | Neighbours' names that contain a person's name |
| 8 | Speed Test | 30 days of history, finished result | A test in progress; failed rows |
| 9 | Protocol Visualizer | TCP or DHCP halfway through, arrows visible | The first, empty step |
| 10 | Lab Mode | Some exercises done, some open | |

## README: one GIF and three stills

| File | What | Size |
|---|---|---|
| `assets/screenshots/hero.gif` | **One story, 12-15 s:** What's Wrong? → click "My internet is slow" → the bars fill → the verdict. Hold the verdict for 3 s. | 1280 px wide, 12 frames a second, under 3 MB |
| `assets/screenshots/devices.png` | Shot 2, cropped to the table | 1600 px wide, under 300 KB |
| `assets/screenshots/network-map.png` | The sanitized export | same |
| `assets/screenshots/isp-report.png` | The top of an exported ISP report in the browser: verdict and outage log | same |

The stills go under "What it answers", side by side. Change the alt text of the GIF in `README.md` with it.

## GitHub settings (by hand, about 2 minutes)

- [ ] Settings → General → Social preview: upload `assets/social/social-preview.png`
- [ ] About (gear icon on the front page): the description still says **"100% local"**, a claim removed everywhere
  else because the update check and vendor lookup do use the internet. Suggested text:
  > Find every device on your network, catch the faults that cause dropouts, and prove an outage to your ISP. Free desktop app for Windows, macOS and Linux. No account, no telemetry.
- [ ] Discussions are on: pin one "Start here: questions and results from your network"
- [ ] After the release: post three or four drafts from `good-first-issues.md`

## Store art (Partner Center)

- [ ] Upload the regenerated `BoxArt-*`, `PosterArt-*` and `AppTileIcon-*` from `assets/store/`. The old box and
  poster art were see-through: the white app name disappeared on a light page
