"""Everyday words for each page, so the command palette (Ctrl+K) finds a tool by
the question a user asks, not only by its name (trust week, session 6).

Measured before this file: 7 of 28 plain-language questions found the right page
(tests/test_palette_plain_language.py). Add phrases the way people actually type
them; a phrase that names two jobs belongs on both pages.
"""
from __future__ import annotations

from ui.nav.labels import NavLabel as L

PAGE_SYNONYMS: dict[str, str] = {
    L.DEVICES: "who is on my wifi who is connected what is this device unknown device "
               "what is connected to my network list devices intruder strange device",
    L.WHATS_WRONG: "internet keeps dropping internet drops out disconnects slow internet "
                   "not working no internet something is wrong fix my network",
    L.TROUBLESHOOT: "internet not working step by step fix help",
    L.SPEED_TEST: "is my internet slow speed bandwidth test download upload mbps",
    L.DNS_STABILITY: "dns slow websites slow to load dns server resolver",
    L.NETWORK_HEALTH_REPORT: "prove outage to isp isp report complaint evidence internet provider",
    L.NETWORK_GRADE: "how good is my network score rating health",
    L.APP_TRAFFIC: "which app uses bandwidth bandwidth hog what is using my internet",
    L.ACTIVE_CONNECTIONS: "which program is connecting block an app firewall",
    L.LIVE_BANDWIDTH: "current bandwidth usage right now traffic",
    L.BANDWIDTH_USAGE: "bandwidth per device who uses the most data",
    L.PORT_SCANNER: "open ports which ports are open port check no admin",
    L.PORT_SCAN_TCP: "open ports stealth syn scan",
    L.SECURITY_OVERVIEW: "is anything exposed is my router hacked am i safe security check",
    L.EXPOSED_TO_INTERNET: "is anything exposed open to the internet upnp port forward",
    L.WIFI_NETWORKS: "wifi channel interference neighbours networks signal strength",
    L.WIFI_HEATMAP: "weak wifi signal dead zone coverage floor plan",
    L.SERVICE_HEARTBEAT: "printer offline nas offline server down is it up",
    L.AVAILABILITY_HISTORY: "printer offline was it down when did it go offline",
    L.HOP_BY_HOP_TRACE: "ping traceroute mtr where is packet loss",
    L.TOOLS_WOL: "wake computer wake on lan ping sweep",
    L.IP_CALCULATOR: "subnet cidr netmask calculator",
    L.NOTIFICATIONS: "alert me by email telegram push notification ntfy",
    L.INVENTORY_CHANGES: "new device joined device left history of devices",
    L.NETWORK_TIMELINE: "what happened today event history",
    L.ARP_SPOOF_WATCH: "man in the middle mitm spoofing gateway hijack",
    L.CVE_LOOKUP: "vulnerability vulnerabilities outdated software security holes",
    L.ROGUE_BRIDGE_STP: "drops every 30 seconds periodic outage spanning tree",
    L.DHCP_ROGUE_MONITOR: "two routers second dhcp server wrong ip address",
    L.UPTIME_SLA: "uptime availability percentage sla",
}
