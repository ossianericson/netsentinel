"""
help_tab.py — build_help_tab() and helper functions for the Help & Reference panel.

Extracted from ui/help.py (Sprint 17) to keep help.py within a manageable size.
The _PAGE_HELP dict remains in ui/help.py.

Usage in dashboard.py:
    from ui.help_tab import build_help_tab
"""
from __future__ import annotations
# ---------------------------------------------------------------------------
# Helpers re-used by build_help_tab()
# ---------------------------------------------------------------------------
from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QColor, QDesktopServices, QFont
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui import styles as _s
from ui.npcap_banner import on_linux
from ui.widgets.review_card import open_review_page

# ── What's New ───────────────────────────────────────────────────────────────
# Hand-written release prose, rewritten once per release as part of /bump.
# `bump_version.py` deliberately never rewrites these — auto-bumping the version
# would relabel the previous release's bullets as the new one, which is exactly
# the defect this pair exists to prevent (v2.1.47 shipped showing v2.1.46's
# bullets under a "What's New in v2.1.47" heading).  The heading renders from
# _WHATS_NEW_VERSION rather than the live app version so that a missed update
# reads as stale-but-truthful instead of mislabelled.
# Enforced by tests/test_version_consistency.py::test_whats_new_version.
_WHATS_NEW_VERSION = "2.9.5"
_WHATS_NEW_ENTRIES = [
    ("Could not listen", "Bandwidth Usage, App Traffic, IoT Behaviour, the Traffic Overlay and the live view of Protocol Visualizer say when they may not listen to the network. They looked as if nothing was going on."),
    ("Fast connections", "Bandwidth Usage, App Traffic and Broadcast Storm keep up with much faster ones. When packets came too fast to count, they say so."),
    ("More makers known", "The maker of a device comes from the IEEE's current list, with small makers too. A few devices show another maker than before, mostly because the company was renamed."),
    ("Network Map", "The view that you used last comes back. After every start it was the interactive one."),
    ("Modem signal", "Automatic speed tests are saved with the 4G/5G signal of your modem. On Hardware, the page of a device says why its last check failed."),
    ("Linux", "NetSentinel is a .deb for Ubuntu and Debian, or an AppImage for every other Linux. It needs no sudo any more, and Settings can start it when you log in."),
    ("Linux repairs", "Network Map no longer closes the app on current Ubuntu versions, links open, and no text is cut or an empty box, whatever fonts your desktop has."),
]


class _TextTable(QTableWidget):
    """Two columns of text without a scroll bar of its own: each row is as high as its text needs
    at this width, and the table as high as its rows."""

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.resizeColumnToContents(0)
        # Not resizeRowsToContents(): it forgets the padding of the style sheet, so a text that
        # fits but for a few pixels stayed on one line and lost its last word.
        room, metrics = self.columnWidth(1) - 24, self.fontMetrics()
        for row in range(self.rowCount()):
            needs = metrics.boundingRect(0, 0, room, 9999, Qt.TextFlag.TextWordWrap,
                                         self.item(row, 1).text())
            self.setRowHeight(row, max(24, needs.height() + 10))
        self.setFixedHeight(self.verticalHeader().length() + 2)


def _page_header(title: str, subtitle: str = "") -> QFrame:
    """
    Returns a QFrame header container with 16/20/12px breathing room and a
    1px bottom divider.  title 18px bold TEXT_PRIMARY, subtitle 11px TEXT_SECONDARY.
    """
    container = QFrame()
    container.setObjectName("pageHeader")
    _s.themed_ss(container, "QFrame#pageHeader {{ background: transparent; border: none;"
        " border-bottom: 1px solid {BORDER}; }}")
    vbox = QVBoxLayout(container)
    vbox.setContentsMargins(20, 16, 20, 12)
    vbox.setSpacing(2)
    t = QLabel(title)
    _s.themed_ss(t, "color:{TEXT_PRIMARY}; font-size:18px; font-weight:bold;"
        "padding:0; background:transparent; border:none;")
    vbox.addWidget(t)
    if subtitle:
        s = QLabel(subtitle)
        _s.themed_ss(s, "color:{TEXT_SECONDARY}; font-size:11px;"
            "padding:0; background:transparent; border:none;")
        vbox.addWidget(s)
    return container


def build_help_tab(window) -> QWidget:
    """Static Help & Reference page.

    Extracted from Dashboard._build_help_tab(). All ``self`` references have
    been replaced with ``window`` so the method can live outside the class
    while still setting attributes (e.g. ``window._update_lbl``) on the
    Dashboard instance.
    """
    from PyQt6.QtWidgets import QApplication

    page = QWidget()
    page.setObjectName("contentArea")
    outer = QVBoxLayout(page)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(10)

    # Page header
    outer.addWidget(_page_header(
        "Help & Reference",
        "Quick-start guide, keyboard shortcuts, and feature reference",
    ))

    # Scrollable body
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setStyleSheet("background: transparent;")

    body = QWidget()
    body.setObjectName("contentArea")
    bl = QVBoxLayout(body)
    bl.setContentsMargins(0, 0, 12, 20)
    bl.setSpacing(12)

    def _section(title: str, rows: list[tuple[str, str]]) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        _s.themed_ss(card, "QFrame#card{{background:{BG_CARD};border:1px solid {BORDER};"
            "border-radius:{CARD_RADIUS};}}")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)

        # title bar
        tb = QFrame()
        tb.setObjectName("cardHeader")
        tb.setFixedHeight(32)
        _s.themed_ss(tb, "background:{BG_CARD};border-bottom:1px solid {CARD_HDR_BORDER};")
        tbl = QHBoxLayout(tb)
        tbl.setContentsMargins(12, 0, 12, 0)
        t = QLabel(title)
        _s.themed_ss(t, "color:{TEXT_PRIMARY};font-weight:bold;font-size:13px;")
        tbl.addWidget(t)
        tbl.addStretch()
        cl.addWidget(tb)

        # rows
        tbl_w = _TextTable(len(rows), 2)
        tbl_w.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        tbl_w.horizontalHeader().setVisible(False)
        tbl_w.verticalHeader().setVisible(False)
        tbl_w.setShowGrid(False)
        tbl_w.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        tbl_w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        _s.themed_ss(tbl_w, "QTableWidget{{background:{BG_CARD};border:none;font-size:11px;}}"
            "QTableWidget::item{{padding:4px 8px;color:{TEXT_PRIMARY};}}")
        tbl_w.horizontalHeader().setStretchLastSection(True)
        tbl_w.verticalHeader().setMinimumSectionSize(24)

        for i, (key, desc) in enumerate(rows):
            k = QTableWidgetItem(key)
            k.setFont(QFont("Consolas", 10))
            k.setForeground(QColor(_s.ACCENT_DARK))
            k.setBackground(QColor(_s.BG_ALT_ROW if i % 2 else _s.BG_CARD))
            d = QTableWidgetItem(desc)
            d.setBackground(QColor(_s.BG_ALT_ROW if i % 2 else _s.BG_CARD))
            tbl_w.setItem(i, 0, k)
            tbl_w.setItem(i, 1, d)

        cl.addWidget(tbl_w)
        return card

    # ── Getting started ──────────────────────────────────────────────────
    intro_card = QFrame()
    intro_card.setObjectName("card")
    _s.themed_ss(intro_card, "QFrame#card{{background:{BG_CARD};border:1px solid {BORDER};"
        "border-radius:{CARD_RADIUS};}}")
    icl = QVBoxLayout(intro_card)
    icl.setContentsMargins(0, 0, 0, 0)
    icl.setSpacing(0)

    itb = QFrame()
    itb.setFixedHeight(32)
    _s.themed_ss(itb, "background:{BG_CARD};border-bottom:1px solid {CARD_HDR_BORDER};")
    itbl = QHBoxLayout(itb)
    itbl.setContentsMargins(12, 0, 12, 0)
    itl = QLabel("Getting Started")
    _s.themed_ss(itl, "color:{TEXT_PRIMARY};font-weight:bold;font-size:13px;")
    itbl.addWidget(itl)
    itbl.addStretch()
    icl.addWidget(itb)

    intro_text = QLabel(
        "<p style='margin:12px 16px 4px 16px; font-size:11px; "
        f"color:{_s.TEXT_PRIMARY}; line-height:1.6;'>"
        "<b>1. Scan your network</b> — click Scan at the top. The devices appear "
        "first; the full scan takes about a minute, longer on a large network.<br><br>"
        "<b>2. Find a page</b> — click an icon on the left to see its pages, or press "
        "Ctrl+K and type what you want to know, such as \"who is on my wifi\".<br><br>"
        "<b>3. Something does not work?</b> — open What's Wrong? and choose what you notice.<br><br>"
        "<b>4. Right-click a device</b> — Copy IP, Copy MAC, Port Scan, How to Fix, "
        "Wake-on-LAN, and more.<br><br>"
        "<b>5. Collect evidence for your provider</b> — let NetSentinel run for at least "
        "30 minutes, then open Network Grade and click Network Health Report. It saves "
        "a web page that you can attach to a support ticket.<br><br>"
        + on_linux(
            "<b>6. No sudo</b> — some pages listen to all network traffic: Broadcast Storm, Rogue Bridge (STP), "
            "ARP Spoof Watch and Bandwidth Usage, and some scans under Security Audit. Where something is "
            "missing for that, the page says at the top what to do.<br><br>",
            "<b>6. Administrator rights are optional</b> — only the pages that listen to all "
            "network traffic need them, and Npcap on Windows: Broadcast Storm, Rogue Bridge (STP), "
            "ARP Spoof Watch and Bandwidth Usage, and some scans under Security Audit.<br><br>") +
        "<b>7. Security Audit tests devices actively</b> — use it only on networks you own "
        "or have written permission to test."
        "</p>"
    )
    intro_text.setWordWrap(True)
    intro_text.setTextFormat(Qt.TextFormat.RichText)
    icl.addWidget(intro_text)
    bl.addWidget(intro_card)

    # ── First 10 Minutes walkthrough ─────────────────────────────────────
    walkthrough_card = QFrame()
    walkthrough_card.setObjectName("card")
    _s.themed_ss(walkthrough_card, "QFrame#card{{background:{BG_CARD};border:1px solid {BORDER};"
        "border-radius:{CARD_RADIUS};}}")
    wcl = QVBoxLayout(walkthrough_card)
    wcl.setContentsMargins(0, 0, 0, 0)
    wcl.setSpacing(0)
    wtb = QFrame()
    wtb.setFixedHeight(32)
    _s.themed_ss(wtb, "background:{BG_CARD};border-bottom:1px solid {CARD_HDR_BORDER};")
    wtbl = QHBoxLayout(wtb)
    wtbl.setContentsMargins(12, 0, 12, 0)
    wtl = QLabel("First 10 Minutes — Guided Walkthrough")
    _s.themed_ss(wtl, "color:{TEXT_PRIMARY};font-weight:bold;font-size:13px;")
    wtbl.addWidget(wtl)
    wtbl.addStretch()
    wcl.addWidget(wtb)
    walkthrough_text = QLabel(
        f"<div style='margin:12px 16px 12px 16px; font-size:11px; "
        f"color:{_s.TEXT_PRIMARY}; line-height:1.7;'>"
        f"<b style='color:{_s.ACCENT};'>Step 1 — See what's on your network</b><br>"
        "Click <b>Scan Network</b> on Home. NetSentinel asks every address in your "
        "network who is there (ARP requests) and lists the devices that answer. "
        "The full scan takes about a minute.<br>"
        "<i>What to look for:</i> any device you don't recognise. Note its MAC address "
        "— the first 6 characters identify the manufacturer (e.g. <code>B8:27:EB</code> = Raspberry Pi).<br><br>"

        f"<b style='color:{_s.ACCENT};'>Step 2 — Check your connection quality</b><br>"
        "Go to <b>DNS &amp; Stability</b>. You'll see a live graph of how fast your router and "
        "the internet answer. A flat line under 10 ms to your router is healthy. "
        "Spikes above 200 ms are delays, and gaps in the line are lost packets.<br>"
        "<i>What to look for:</i> regular drops every 30–45 seconds often mean a "
        "device on your network is winning the STP Root Bridge election. "
        "See <i>Learn Networking</i> below for what that means.<br><br>"

        f"<b style='color:{_s.ACCENT};'>Step 3 — Diagnose a specific problem</b><br>"
        "Open <b>What's Wrong?</b>, pick the symptom that matches what you're seeing "
        "(slow internet, dropping connection, can't connect, or a specific service being "
        "unreachable), and NetSentinel runs the right sequence of ping, DNS, and traceroute "
        "checks for that symptom automatically.<br>"
        "<i>What to look for:</i> the plain-English verdict at the end tells you whether "
        "the problem is on your network or upstream with your ISP.<br><br>"

        f"<b style='color:{_s.ACCENT};'>Step 4 — Get your Network Grade</b><br>"
        "Open <b>Network Grade</b>. The A–F score across 8 dimensions tells you "
        "where your network ranks. Each one has a tip, and a D or F also a "
        "<b>Fix this</b> link to the right page.<br>"
        "<i>What to look for:</i> a low grade for Network Device Safety means that high-risk "
        "devices were found, and one for Spanning Tree Health a rogue bridge.<br><br>"

        f"<b style='color:{_s.ACCENT};'>Step 5 — Let it run in the background</b><br>"
        "Leave NetSentinel open for 30+ minutes while you use your network normally. "
        "The <b>Network Logger</b> and <b>Availability History</b> pages build up "
        "timestamped evidence. Then the Network Health Report on <b>Network Grade</b> "
        "is a web page you can attach to an ISP support ticket — "
        "with hop-by-hop packet loss, outage timestamps, and DNS latency data.<br><br>"

        f"<b style='color:{_s.ACCENT};'>Tip — Right-click everything</b><br>"
        "The tables in NetSentinel have a context menu. Right-click any device "
        "for <b>Copy IP</b>, <b>Copy MAC</b>, <b>Port Scan</b>, <b>How to Fix</b>, "
        "and <b>Wake-on-LAN</b>. Right-click any scan result for remediation guidance."
        "</div>"
    )
    walkthrough_text.setWordWrap(True)
    walkthrough_text.setTextFormat(Qt.TextFormat.RichText)
    wcl.addWidget(walkthrough_text)
    bl.addWidget(walkthrough_card)

    # ── Keyboard shortcuts ───────────────────────────────────────────────
    bl.addWidget(_section("Keyboard Shortcuts", [
        # Navigation
        ("Ctrl + K",           "Open command palette — fuzzy-search any page or action"),
        ("Ctrl + F",           "Focus sidebar search"),
        ("?",                  "Show keyboard shortcuts reference (press from anywhere)"),
        ("Escape",             "Close flyout panel / dismiss command palette"),
        # Quick-jump (Alt + number)
        ("Alt + 1",            "Jump to Dashboard"),
        ("Alt + 2",            "Jump to Devices"),
        ("Alt + 3",            "Jump to Speed Test"),
        ("Alt + 4",            "Jump to What's Wrong?"),
        ("Alt + 5 / Ctrl+L",   "Jump to Network Logger"),
        ("Ctrl + ,",           "Open Settings"),
        ("Ctrl + S",           "Save inventory annotations (Devices/Inventory page)"),
        # Application
        ("Ctrl + Shift + H",   "Quick Check Window — compact floating health status"),
        ("Ctrl + Q",           "Quit application"),
        # Tables & rows
        ("J / K",              "Next / previous row in any table"),
        ("Right-click row",    "Context menu: Copy IP / Copy MAC / How to Fix / Port Scan / WoL"),
        ("Click column header","Sort table by that column"),
        # macOS equivalents
        ("⌘ + K",             "Command palette (macOS)"),
        ("⌘ + Q",             "Quit (macOS)"),
    ]))

    # ── Feature reference ────────────────────────────────────────────────
    bl.addWidget(_section(on_linux("Core Features", "Core Features (no admin required for most)"), [
        ("Devices",              "ARP scan — every device with IP, MAC, vendor, model, type, risk"),
        ("Rogue Bridge (STP)",   "Captures BPDUs and flags devices stealing the Root Bridge role"),
        ("Broadcast Storm",      "Measures broadcast/multicast flood levels by source device"),
        ("WiFi Networks",        "Hidden SSIDs, rogue APs, co-channel interference, WPS flags"),
        ("DNS & Stability",      "Live ping + DNS latency graph with STP reconvergence detection"),
        ("What's Wrong?",        "Pick a symptom, get a sequenced scan and a plain-English verdict"),
        ("Network Logger",       "Long-term logger — timestamped outage evidence for ISP disputes"),
        ("Availability History", "Per-target uptime log with expandable incident detail per row"),
        ("Network Grade",        "A–F score across 8 dimensions with an exportable Network Health Report"),
        ("Root Cause Correlator","Correlates STP, Storm, DNS, and Logger data — ISP vs local verdict"),
        ("IoT Behaviour",        "Baselines normal IoT traffic, alerts on port scanning or new servers"),
        ("IPv6 Devices",         "Link-local segment sweep via OS neighbour cache and ping"),
        ("Service Heartbeat",    "Monitor uptime and response time of any host:port — custom target list"),
        ("Active Connections",   "Live table of current TCP/UDP connections with process and remote IP"),
        ("WiFi Heatmap",         "Import floor plan, record signal-strength readings, IDW heatmap overlay per AP"),
        ("Geolocation Map",      "World-map plot of internet-facing IPs — MaxMind GeoLite2 local DB, no external API"),
        ("Custom Triggers",      'Alert expressions: avg(rtt["ip"], 5m) > 80 — visual builder, test now, cooldown'),
        ("Protocol Visualizer",  "Animated diagrams of 10 protocols (ARP, DNS, TCP, DHCP, STP, OSPF, NAT, VLAN, TLS, ICMP) using your real scan data"),
        ("Lab Mode",             "Hands-on sandbox exercises for learning networking protocols step by step"),
    ]))

    bl.addWidget(_section("Monitor, Analysis & Automation Features", [
        ("Hop-by-Hop Trace",     "Continuous MTR — live per-hop loss % and RTT, updating every cycle"),
        ("Tools & Wake-on-LAN",  "Wake-on-LAN sender and New Device Alerts baseline diff"),
        ("Port Scanner",         "TCP port scanner (Fast / Normal / Low) with service banners — no admin required"),
        ("Network Map",          "Visual topology diagram of devices and their relationships"),
        ("ARP Spoof Watch",      "Detects ARP poisoning and MITM attacks in real time"),
        ("Network Info",         "This PC's IP, gateway, DNS, DHCP lease and adapters; router admin link"),
        ("DHCP Leases",          "DHCP lease inventory — all IPs handed out by your router"),
        ("DHCP Rogue Monitor",   "Actively probes for rogue DHCP servers via crafted Discover packets"),
        ("Bandwidth Usage",      "Per-device rx/tx bps monitor via live packet capture"),
        ("Scheduled Scans",      "Automated scans every N minutes with desktop notifications"),
        ("SNMP Device Info",     "Polls SNMPv1/v2c OIDs — no extra dependencies required"),
        ("Syslog Viewer",        "Collects syslog messages from routers, switches, and servers"),
        ("SNMP Trap Receiver",   "Receives SNMP trap messages from network devices"),
        ("Trend Forecasts",      "Straight-line trends in latency, packet loss and jitter, with time to threshold"),
        ("Config Snapshots",     "Timestamped network configuration snapshots with diff highlighting"),
        ("Maintenance Windows",  "Schedule maintenance periods to suppress alerts during planned downtime"),
        ("Automation Hooks",     "Fire webhook / run script when network events occur — device-down, high RTT, new device"),
        ("Network Doc",          "Auto-generates HTML/Markdown snapshot: inventory, services, topology, TLS"),
        ("MQTT / Home Assistant","Publish device/metric events to MQTT broker; HA Discovery payloads"),
    ]))

    bl.addWidget(_section(on_linux("Security Audit Features", "Security Audit Features (some need administrator rights)"), [
        ("Port Scan (TCP)",       on_linux("SYN scanner — fast, and a device does not log it. Without the right to listen: "
                                           "ordinary connections", "Raw SYN scanner — stealthy, fast, admin required")),
        ("Port Scan (UDP)",       "UDP service discovery"),
        ("OS Detection",          "OS fingerprinting via TTL + banner + SYN probe"),
        ("Device Risk Score",     "Per-device numeric risk score with remediation guidance"),
        ("CVE Lookup",            "NVD API v2 CVE lookup for detected software/services"),
        ("Exposed to Internet",   "WAN IP, CGNAT detection, UPnP port mapping enumeration"),
        ("Login Test",            "Checks an SSH login (with your key) on devices you own"),
        ("Full Device Discovery", "Parallel ARP + ICMP + TCP SYN + mDNS discovery"),
        ("Windows Shares (SMB)",  "NetBIOS + SMB share and user enumeration"),
        ("Private Endpoint Check","DNS/TCP/TLS reachability checker for cloud private endpoints"),
        ("Cloud Metadata Probe",  "Detects SSRF exposure via cloud VM metadata endpoint access"),
    ]))

    # ── What's New ───────────────────────────────────────────────────────
    # Content lives in the module-level _WHATS_NEW_* pair at the top of this file.
    app_ver = QApplication.applicationVersion()
    bl.addWidget(_section(f"What's New in v{_WHATS_NEW_VERSION}", _WHATS_NEW_ENTRIES))

    # ── Requirements ─────────────────────────────────────────────────────
    bl.addWidget(_section("Requirements & Notes", [
        *on_linux(
            [("Listening to the network", "STP, Storm, ARP Watch, Bandwidth and the SYN scan need it. Each of these pages "
                                          "says at the top how to allow it")],
            [("Administrator rights",  "Required for STP, Storm, ARP Watch, Bandwidth, SYN scan"),
             ("Npcap (Windows)",        "Required for raw packet capture — https://npcap.com (free)")]),
        ("Python 3.11+",           "If running from source: pip install -r requirements.txt"),
    ]))

    # ── Risk Level Guide ──────────────────────────────────────────────────
    risk_card = QFrame()
    risk_card.setObjectName("card")
    _s.themed_ss(risk_card, "QFrame#card{{background:{BG_CARD};border:1px solid {BORDER};"
        "border-radius:{CARD_RADIUS};}}")
    rcl = QVBoxLayout(risk_card)
    rcl.setContentsMargins(0, 0, 0, 0)
    rcl.setSpacing(0)
    rtb = QFrame()
    rtb.setFixedHeight(32)
    _s.themed_ss(rtb, "background:{BG_CARD};border-bottom:1px solid {CARD_HDR_BORDER};")
    rtbl = QHBoxLayout(rtb)
    rtbl.setContentsMargins(12, 0, 12, 0)
    rtl = QLabel("Risk Level Guide")
    _s.themed_ss(rtl, "color:{TEXT_PRIMARY};font-weight:bold;font-size:13px;")
    rtbl.addWidget(rtl)
    rtbl.addStretch()
    rcl.addWidget(rtb)

    # Badges show the wording users see in tables (risk_to_label), never the
    # internal codes — "CLEAN" and "STORM" are not user-facing labels.
    from ui.tabs_helpers import risk_to_label
    _risk_rows = [
        ("CLEAN",   "GREEN",    "GREEN_BG",  "No threats or issues detected. All devices are expected."),
        ("LOW",     "ACCENT",   "BG_CARD",   "Minor or informational — no immediate action required."),
        ("MEDIUM",  "AMBER",    "AMBER_BG",  "Review soon. Examples: unknown device, degraded RTT, an active issue to investigate."),
        ("HIGH",    "RED",      "RED_BG",    "Serious threat detected — ARP spoof, rogue bridge, rogue DHCP."),
        ("STORM",   "RED",      "RED_BG",    "Broadcast storm in progress — network performance is impacted now."),
        ("UNKNOWN", "TEXT_MUTED", "BG_CARD", "Device or result could not be classified. Check manually."),
    ]
    for lvl, fg_name, bg_name, meaning in _risk_rows:
        rw = QWidget()
        _s.themed_ss(rw, lambda bn=bg_name: f"background:{getattr(_s, bn)};")
        rwl = QHBoxLayout(rw)
        rwl.setContentsMargins(12, 4, 12, 4)
        rwl.setSpacing(10)
        badge = QLabel(risk_to_label(lvl))
        badge.setFixedWidth(130)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _s.themed_ss(badge, lambda fn=fg_name: (
            f"color:{getattr(_s, fn)};font-size:10px;font-weight:bold;"
            f"border:1px solid {getattr(_s, fn)};border-radius:3px;padding:1px 4px;"
            f"background:transparent;"
        ))
        ml = QLabel(meaning)
        _s.themed_ss(ml, "font-size:11px;color:{TEXT_PRIMARY};background:transparent;")
        rwl.addWidget(badge)
        rwl.addWidget(ml, 1)
        rcl.addWidget(rw)
    bl.addWidget(risk_card)

    # ── Common Scenarios ──────────────────────────────────────────────────
    bl.addWidget(_section("I want to…  (Common Scenarios)", [
        ("…see every device on my network",       "Devices — run a scan"),
        ("…find out why my internet is slow",     "What's Wrong? → My internet is slow. Network Logger for long-term evidence"),
        ("…detect if someone is on my WiFi",      "Devices → look for one you do not know; Inventory Changes shows who joined"),
        ("…prove to my ISP the problem is theirs","Network Logger for 30+ min → Network Grade → Network Health Report"),
        ("…check if a device is hacked",          "Device Risk Score + CVE Lookup (Security Audit section)"),
        ("…monitor uptime of my servers",         "Service Heartbeat → add hosts + ports to watch"),
        ("…see all open ports on a device",       "Port Scanner (Analysis section)"),
        ("…detect ARP spoofing / MITM attack",    "ARP Spoof Watch (Analysis section)"),
        ("…see who is using the most bandwidth",  "Bandwidth Usage (Monitor section)"),
        ("…check TLS certificate expiry",         "TLS & Exposure (Security Audit section)"),
        ("…trace packet loss hop-by-hop",         "Hop-by-Hop Trace / MTR (Analysis section)"),
        ("…map WiFi coverage in a room",          "WiFi Heatmap (Discover section) — import floor plan, walk space, render heatmap"),
        ("…see where threat IPs are located",     "Geolocation Map (Analysis section) — import from Threat Intel or add IPs manually"),
        ("…alert on custom metric thresholds",    "Custom Triggers (Automation section) — write expressions like avg(rtt,5m)>80"),
        ("…trigger automation when a host drops", "Automation Hooks (Automation section) — add webhook/script rule for device-down event"),
        ("…send events to Home Assistant",        "MQTT / Home Assistant (Automation section) — configure broker, enable Discovery"),
        ("…change the colour theme",              "⚙ Settings → Appearance — Colour Theme"),
        ("…see how ARP/DNS/TCP actually works",   "Protocol Visualizer (Education section) — animated diagrams using your real scan data"),
        ("…see a summary in my web browser",      "Web Dashboard — turn on the REST API (Automation section), then open http://localhost:8765/dashboard on this PC"),
        ("…get a weekly health summary",          "Notifications (Reports section) → tick Send weekly summary"),
        ("…forecast when my network will degrade","Trend Forecasts (Analysis section) — latency, loss and jitter trends with time to threshold"),
    ]))

    # ── Glossary ──────────────────────────────────────────────────────────
    bl.addWidget(_section("Glossary — Key Terms", [
        ("ARP",            "Address Resolution Protocol — maps IP addresses to MAC addresses on a LAN"),
        ("ARP Spoofing",   "Attack where a device sends fake ARP replies to redirect traffic through it"),
        ("BPDU",           "Bridge Protocol Data Unit — packets used by switches to elect the Root Bridge"),
        ("CGNAT",          "Carrier-Grade NAT — ISP shares one public IP across many customers; you can't host servers"),
        ("CVE",            "Common Vulnerabilities and Exposures — public database of known security flaws"),
        ("DHCP",           "Dynamic Host Configuration Protocol — server that hands out IP addresses automatically"),
        ("DNS",            "Domain Name System — translates names like google.com to IP addresses"),
        ("DNS Leak",       "When your DNS queries go to your ISP's server instead of your chosen one (privacy risk)"),
        ("Jitter",         "Variation in packet arrival time — high jitter causes choppy voice/video calls"),
        ("MAC address",    "Hardware address burned into a network adapter — unique per device (first 3 bytes = vendor OUI)"),
        ("mDNS",           "Multicast DNS — lets devices announce themselves on the LAN without a central server"),
        ("MITM",           "Man-in-the-Middle — attacker intercepts traffic between two parties"),
        ("MTR",            "My TraceRoute — combines ping and traceroute, showing loss % at each hop"),
        ("Npcap",          "Windows packet capture driver required for raw network access (free, from npcap.com)"),
        ("OUI",            "Organizationally Unique Identifier — the first 3 bytes of a MAC that identify the vendor"),
        ("RTT",            "Round-Trip Time — how long a packet takes to travel to a host and back (in ms)"),
        ("SNMP",           "Simple Network Management Protocol — queries routers/switches for status data"),
        ("SSRF",           "Server-Side Request Forgery — server makes unintended requests; exploits cloud metadata APIs"),
        ("STP",            "Spanning Tree Protocol — prevents loops in switched networks by electing a Root Bridge"),
        ("Subnet",         "A range of IP addresses within a network, e.g. 192.168.1.0/24 = 256 addresses"),
        ("SYN scan",       "Port scan technique using half-open TCP connections — stealthy, fast" + on_linux("", ", needs admin rights")),
        ("TLS",            "Transport Layer Security — encrypts connections (HTTPS, SMTPS, etc.); replaces SSL"),
        ("UPnP",           "Universal Plug and Play — lets devices open ports on your router automatically (security risk)"),
        ("WAN IP",         "Your external public IP address as seen by the internet"),
    ]))

    # ── Learn Networking ─────────────────────────────────────────────────
    learn_card = QFrame()
    learn_card.setObjectName("card")
    _s.themed_ss(learn_card, "QFrame#card{{background:{BG_CARD};border:1px solid {BORDER};"
        "border-radius:{CARD_RADIUS};}}")
    lcl = QVBoxLayout(learn_card)
    lcl.setContentsMargins(0, 0, 0, 0)
    lcl.setSpacing(0)
    ltb = QFrame()
    ltb.setFixedHeight(32)
    _s.themed_ss(ltb, "background:{BG_CARD};border-bottom:1px solid {CARD_HDR_BORDER};")
    ltbl = QHBoxLayout(ltb)
    ltbl.setContentsMargins(12, 0, 12, 0)
    ltl = QLabel("Learn Networking — How Your Network Actually Works")
    _s.themed_ss(ltl, "color:{TEXT_PRIMARY};font-weight:bold;font-size:13px;")
    ltbl.addWidget(ltl)
    ltbl.addStretch()
    lcl.addWidget(ltb)
    learn_text = QLabel(
        f"<div style='margin:12px 16px 14px 16px; font-size:11px; "
        f"color:{_s.TEXT_PRIMARY}; line-height:1.75;'>"

        f"<b style='font-size:12px; color:{_s.ACCENT};'>Your home network at a glance</b><br>"
        "Your <b>router</b> sits between two worlds: the <b>WAN</b> (your ISP — the internet) "
        "and the <b>LAN</b> (your home devices). Every device on the LAN gets two addresses: "
        "a <b>MAC address</b> (burned into the hardware, identifies the manufacturer, never changes) "
        "and an <b>IP address</b> (assigned by DHCP, can change on reconnect). "
        "Your router runs <b>DHCP</b> to hand out IPs automatically and <b>DNS</b> to translate "
        "names like <i>google.com</i> into the IP addresses that packets actually travel to.<br><br>"

        f"<b style='font-size:12px; color:{_s.ACCENT};'>How the scan works — ARP</b><br>"
        "<b>ARP</b> (Address Resolution Protocol) is how devices on a LAN find each other. "
        "When your computer wants to talk to 192.168.1.1, it broadcasts <i>"
        "\"Who has 192.168.1.1?\"</i> — every device on the subnet hears this. "
        "The device with that IP replies with its MAC address. "
        "NetSentinel sends an ARP request to every address in your subnet simultaneously, "
        "then listens for replies — revealing every active device without any special permissions.<br><br>"

        f"<b style='font-size:12px; color:{_s.ACCENT};'>Reading RTT — what the numbers mean</b><br>"
        "<b>RTT</b> (Round-Trip Time) is how long a packet takes to travel to a host and "
        "return, measured in milliseconds. Good benchmarks: <b>&lt; 1 ms</b> to your router "
        "(same LAN); <b>&lt; 20 ms</b> to your ISP gateway; <b>&lt; 50 ms</b> to major internet "
        "servers. Over <b>100 ms</b> consistently to 8.8.8.8 means your connection is struggling. "
        "<b>Jitter</b> (variation between readings) matters for voice and video — "
        "a stable 30 ms line is better than one that swings between 5 ms and 200 ms.<br><br>"

        f"<b style='font-size:12px; color:{_s.ACCENT};'>Spanning Tree Protocol (STP) — the hidden troublemaker</b><br>"
        "STP prevents network loops by electing one device as the <b>Root Bridge</b> — "
        "all traffic flows through it. Your router should win this election. "
        "But mesh WiFi nodes, smart TVs, and game consoles connected via Ethernet also "
        "participate in STP. If any device has a lower <i>Bridge ID</i> than your router, "
        "it wins the election — and your router blocks its own uplink port while the "
        "new root reconverges the network. This causes <b>15–45 second outages every few minutes</b> "
        "that ISP support always blames on WiFi interference. "
        "NetSentinel captures the BPDU packets that reveal which device is doing this.<br><br>"

        f"<b style='font-size:12px; color:{_s.ACCENT};'>ARP spoofing — how MITM attacks work</b><br>"
        "Because ARP has no authentication, a device can send <i>fake</i> ARP replies: "
        "<i>\"I have the IP of your router — send traffic to my MAC instead.\"</i> "
        "Every device on the LAN updates its ARP cache with the lie. Now all your traffic "
        "flows through the attacker's machine, which reads it and forwards it on — "
        "a classic <b>Man-in-the-Middle (MITM)</b> attack. "
        "NetSentinel detects this by watching for IP-to-MAC mapping conflicts in ARP traffic.<br><br>"

        f"<b style='font-size:12px; color:{_s.ACCENT};'>Broadcast storms — when traffic eats itself</b><br>"
        "ARP requests, mDNS queries, and DHCP discovery are all <b>broadcasts</b> — "
        "every device on the LAN must process each one. Normally this is a tiny background noise. "
        "But a network loop (two cables between the same two switches), a misconfigured device, "
        "or a compromised machine can generate thousands of broadcasts per second. "
        "Every device spends all its time processing broadcasts and has no capacity left for "
        "real traffic. This looks exactly like an ISP outage — but the problem is entirely local. "
        "The Broadcast Storm tab shows the flood rate and which device is the source.<br><br>"

        f"<b style='font-size:12px; color:{_s.ACCENT};'>DNS — the phone book, and why it affects speed</b><br>"
        "Every website visit starts with a DNS lookup before a single byte of content loads. "
        "If your DNS resolver is slow, <i>every</i> page has a hidden delay. "
        "ISP-provided DNS servers are often 30–100 ms. "
        "Cloudflare (1.1.1.1) and Google (8.8.8.8) are typically under 10 ms from most locations. "
        "A <b>DNS leak</b> happens when your DNS queries bypass your VPN or privacy settings "
        "and go to your ISP instead — revealing every site you visit. "
        "Running <b>What's Wrong?</b> with the \"slow internet\" symptom checks your current "
        "DNS resolver as part of its sequenced scan.<br><br>"

        f"<b style='font-size:12px; color:{_s.ACCENT};'>Open ports — what they reveal</b><br>"
        "Every service on a device listens on a numbered <b>port</b>. "
        "Port 22 = SSH (remote terminal), 80 = HTTP, 443 = HTTPS, "
        "3389 = Windows Remote Desktop, 8080 = admin web interfaces. "
        "If a device has unexpected management ports open — especially from the WAN — "
        "it may be misconfigured or compromised. "
        "A <b>SYN scan</b> (Security Audit mode) sends a half-open TCP connection to each port "
        "and measures whether something replies — fast, precise, and " + on_linux("needs a right of its own", "requires admin rights") +
        " because it bypasses the normal OS socket layer.<br><br>"

        f"<b style='font-size:12px; color:{_s.ACCENT};'>The Network Grade — what each dimension measures</b><br>"
        "<b>Uptime</b> — % of time your internet target was reachable in the last 24h. "
        "<b>Latency</b> — average RTT to internet; A = under 20 ms, F = over 150 ms. "
        "<b>Jitter</b> — RTT variance; A = under 5 ms, F = over 50 ms. "
        "<b>DNS Speed</b> — fastest resolver found vs slowest. "
        "<b>Download Speed</b> — measured against your expected throughput. "
        "<b>Device Safety</b> — any HIGH or CRITICAL risk devices drag this down. "
        "<b>STP Health</b> — any rogue bridge detected = instant F. "
        "<b>Storm Level</b> — broadcast packets per second vs your LAN capacity."
        "</div>"
    )
    learn_text.setWordWrap(True)
    learn_text.setTextFormat(Qt.TextFormat.RichText)
    lcl.addWidget(learn_text)
    bl.addWidget(learn_card)

    # ── Appearance / Theme → redirect to Settings ─────────────────────────
    appear_callout = QFrame()
    appear_callout.setObjectName("card")
    _s.themed_ss(appear_callout, "QFrame#card{{background:{BG_CARD};border:1px solid {BORDER};"
        "border-radius:{CARD_RADIUS};}}")
    acl = QVBoxLayout(appear_callout)
    acl.setContentsMargins(0, 0, 0, 0)
    acl.setSpacing(0)
    atb = QFrame()
    atb.setFixedHeight(32)
    _s.themed_ss(atb, "background:{BG_CARD};border-bottom:1px solid {CARD_HDR_BORDER};")
    atbl = QHBoxLayout(atb)
    atbl.setContentsMargins(12, 0, 12, 0)
    atl = QLabel("Appearance & Customisation")
    _s.themed_ss(atl, "color:{TEXT_PRIMARY};font-weight:bold;font-size:13px;")
    atbl.addWidget(atl)
    atbl.addStretch()
    acl.addWidget(atb)
    abody = QWidget()
    _s.themed_ss(abody, "background:{BG_CARD};")
    abl = QHBoxLayout(abody)
    abl.setContentsMargins(16, 10, 16, 12)
    abl.setSpacing(12)
    ainfo = QLabel(
        "Colour themes, display preferences, and shortcuts are managed in one place."
    )
    _s.themed_ss(ainfo, "font-size:11px;color:{TEXT_SECONDARY};background:transparent;")
    abl.addWidget(ainfo, 1)
    btn_go_settings = QPushButton("⚙  Open Settings")
    _s.themed_ss(btn_go_settings, "QPushButton{{background:{ACCENT};color:{NAV_BAR};"
        "border:1px solid {ACCENT};border-radius:4px;"
        "padding:5px 14px;font-size:11px;font-weight:bold;}}"
        "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
    btn_go_settings.clicked.connect(
        lambda: window._open_settings_dialog()
    )
    abl.addWidget(btn_go_settings)
    acl.addWidget(abody)
    bl.addWidget(appear_callout)

    # ── Full documentation ───────────────────────────────────────────────
    _DOCS_URL = "https://ossianericson.github.io/netsentinel/"
    docs_card = QFrame()
    docs_card.setObjectName("card")
    _s.themed_ss(docs_card, "QFrame#card{{background:{BG_CARD};border:1px solid {BORDER};"
        "border-radius:{CARD_RADIUS};}}")
    dcl = QVBoxLayout(docs_card)
    dcl.setContentsMargins(0, 0, 0, 0)
    dcl.setSpacing(0)
    dtb = QFrame()
    dtb.setFixedHeight(32)
    _s.themed_ss(dtb, "background:{BG_CARD};border-bottom:1px solid {CARD_HDR_BORDER};")
    dtbl = QHBoxLayout(dtb)
    dtbl.setContentsMargins(12, 0, 12, 0)
    dtl = QLabel("Full Documentation")
    _s.themed_ss(dtl, "color:{TEXT_PRIMARY};font-weight:bold;font-size:13px;")
    dtbl.addWidget(dtl)
    dtbl.addStretch()
    dcl.addWidget(dtb)
    dbody = QHBoxLayout()
    dbody.setContentsMargins(16, 10, 16, 12)
    dbody.setSpacing(12)
    dinfo = QLabel(
        "The full documentation site covers every feature in depth, with a networking "
        "guide, jargon dictionary, and troubleshooting patterns — browsable online."
    )
    dinfo.setWordWrap(True)
    _s.themed_ss(dinfo, "font-size:11px;color:{TEXT_SECONDARY};background:transparent;")
    dbody.addWidget(dinfo, 1)
    btn_open_docs = QPushButton("Open Documentation Site")
    btn_open_docs.setObjectName("btnNetRefresh")
    btn_open_docs.setFixedWidth(180)
    btn_open_docs.clicked.connect(
        lambda: QDesktopServices.openUrl(QUrl(_DOCS_URL))
    )
    dbody.addWidget(btn_open_docs)
    dcl.addLayout(dbody)
    bl.addWidget(docs_card)

    # ── Check for updates ─────────────────────────────────────────────────
    from modules.utils import is_store_app, store_update_url  # noqa: PLC0415
    _store_build = is_store_app()
    update_card = QFrame()
    update_card.setObjectName("card")
    _s.themed_ss(update_card, "QFrame#card{{background:{BG_CARD};border:1px solid {BORDER};"
        "border-radius:{CARD_RADIUS};}}")
    ucl = QVBoxLayout(update_card)
    ucl.setContentsMargins(0, 0, 0, 0)
    ucl.setSpacing(0)
    utb = QFrame()
    utb.setFixedHeight(32)
    _s.themed_ss(utb, "background:{BG_CARD};border-bottom:1px solid {CARD_HDR_BORDER};")
    utbl = QHBoxLayout(utb)
    utbl.setContentsMargins(12, 0, 12, 0)
    utl = QLabel("Updates")
    _s.themed_ss(utl, "color:{TEXT_PRIMARY};font-weight:bold;font-size:13px;")
    utbl.addWidget(utl)
    utbl.addStretch()
    ucl.addWidget(utb)
    ubody = QHBoxLayout()
    ubody.setContentsMargins(12, 8, 12, 10)
    if _store_build:
        window._update_lbl = QLabel(
            "Updates are managed by the Microsoft Store and install automatically."
        )
    else:
        window._update_lbl = QLabel(f"Current version: v{app_ver}")
    _s.themed_ss(window._update_lbl, "font-size:11px;color:{TEXT_PRIMARY};")
    ubody.addWidget(window._update_lbl, 1)
    if _store_build:
        btn_update = QPushButton("Open Microsoft Store")
        btn_update.setObjectName("btnNetRefresh")
        btn_update.setFixedWidth(160)
        btn_update.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl(store_update_url()))
        )
    else:
        btn_update = QPushButton("Check for Updates")
        btn_update.setObjectName("btnNetRefresh")
        btn_update.setFixedWidth(140)
        btn_update.clicked.connect(window._check_for_updates)
    ubody.addWidget(btn_update)
    btn_rate = QPushButton("Rate NetSentinel")
    btn_rate.setObjectName("btnNetRefresh")
    btn_rate.setFixedWidth(140)
    btn_rate.clicked.connect(lambda _checked=False: open_review_page())
    ubody.addWidget(btn_rate)
    ucl.addLayout(ubody)
    bl.addWidget(update_card)

    bl.addStretch()
    scroll.setWidget(body)
    outer.addWidget(scroll, 1)
    return page
