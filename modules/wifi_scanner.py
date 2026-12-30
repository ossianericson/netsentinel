"""
Module 4 — Hidden SSID & Co-Channel Interference Scanner

Uses the system WiFi adapter to scan for:
  - Hidden / broadcast-suppressed SSIDs
  - Networks sharing channels with your primary connection
  - Known rogue setup SSIDs (GoogleSetup, _setup, Nest, etc.)
  - WPS-enabled networks (PIN brute-force attack surface)
  - Connected client list (devices associated to *your* AP, Windows only)

Windows: netsh wlan show networks mode=bssid  +  netsh wlan show hostednetwork
macOS:   /System/Library/PrivateFrameworks/Apple80211.framework/.../airport -s
Linux:   nmcli dev wifi  (fallback: iwlist scanning)
"""

import logging
import platform
import re
import subprocess
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from modules.app_paths import OUTSIDE_THE_SNAP, snap

_log = logging.getLogger(__name__)

# SSIDs that devices broadcast while they wait to be set up (case-insensitive).
# "nest" needs a suffix: as a bare substring it matched "Ernest" and "Honest Cafe",
# and "The Nest" is an ordinary name for a home network.
ROGUE_SSID_PATTERNS = [
    r"googlesetup",
    r"_setup",
    r"^nest[-_ ]?[0-9a-f]{4}",
    r"_goog",
    r"chromecast",
    r"eerosetup",
    r"ring[-_]setup",
]

# Known 2.4GHz non-overlapping channels
CHANNELS_24GHZ = {1, 6, 11}
# Common 5GHz channels
CHANNELS_5GHZ = {36, 40, 44, 48, 149, 153, 157, 161}


@dataclass
class NetworkInfo:
    ssid: str           # empty string = hidden
    bssid: str
    channel: int = 0
    signal_dbm: int = -100
    band: str = "Unknown"   # 2.4GHz / 5GHz / 6GHz
    is_hidden: bool = False
    is_rogue_ssid: bool = False
    co_channel_conflict: bool = False
    wps_enabled: bool = False   # WPS detected (PIN brute-force risk)
    authentication: str = ""    # WPA2, WPA3, Open, etc.
    verdict: str = ""


@dataclass
class ConnectedClient:
    """A device currently associated to this machine's hosted/AP interface."""
    mac: str
    ip: str = ""
    hostname: str = ""
    signal_dbm: int = -100


@dataclass
class WifiScanResult:
    networks: List[NetworkInfo] = field(default_factory=list)
    my_channel: int = 0
    my_ssid: str = ""
    hidden_count: int = 0
    rogue_count: int = 0
    co_channel_count: int = 0
    wps_count: int = 0
    connected_clients: List[ConnectedClient] = field(default_factory=list)
    plain_verdict: str = ""
    error: str = ""


# ---------------------------------------------------------------------------
# Platform-specific WiFi scan
# ---------------------------------------------------------------------------

class WifiScanUnavailable(Exception):
    """The networks could not be listed, and why, in words for the page."""


_MACOS_NO_TOOL = (
    "This version of macOS does not let NetSentinel list WiFi networks: Apple removed the tool "
    "it uses in macOS 14.4. Your WiFi is fine. To see nearby networks, hold Option, click the "
    "WiFi icon in the menu bar, open Wireless Diagnostics, then choose Window > Scan."
)


def _netsh_failure(exc: Exception) -> str:
    """Why `netsh wlan` failed. Its text is translated; the settings address in it is not."""
    if "ms-settings:privacy-location" in str(getattr(exc, "output", "") or ""):
        return (
            "Windows only shows WiFi networks to apps when location access is on. Turn it on in "
            "Settings > Privacy & security > Location, including \"Let desktop apps access your "
            "location\", then scan again."
        )
    return (
        "Windows could not list WiFi networks. This PC may have no WiFi adapter, or its WiFi "
        "may be turned off. On a PC that uses a network cable this is normal."
    )


_SSID_LINE_RE = re.compile(r"^[ \t]*SSID[ \t]+:[ \t]?(.*?)[ \t\r]*$", re.MULTILINE)
_MAC_VALUE_RE = re.compile(r":\s*((?:[0-9a-f]{2}:){5}[0-9a-f]{2})\s*$", re.MULTILINE | re.IGNORECASE)


def parse_wifi_links(raw: str) -> Dict[str, Tuple[str, int]]:
    """`netsh wlan show interfaces` -> adapter MAC -> (SSID, signal %).

    Each adapter is one paragraph; its own address comes before the access point's. Labels
    are translated, "SSID" and the values are not.
    """
    links: Dict[str, Tuple[str, int]] = {}
    for block in re.split(r"\r?\n[ \t]*\r?\n", raw):
        mac, ssid, signal = (rx.search(block) for rx in (_MAC_VALUE_RE, _SSID_LINE_RE, _SIGNAL_PCT_RE))
        if mac and ssid:
            links[mac.group(1).lower()] = (ssid.group(1), int(signal.group(1)) if signal else -1)
    return links


def add_wifi_links(adapters: List[dict]) -> None:
    """Fill "ssid" and "signal_pct" of the Wi-Fi adapters that are connected, in place.

    macOS hides both from other programs, so there they stay unknown.
    """
    wifi = [a for a in adapters if a.get("type") == "Wi-Fi" and a.get("connected")]
    system = platform.system()
    if not wifi or system == "Darwin":
        return
    try:
        if system == "Windows":
            links = parse_wifi_links(subprocess.check_output(
                ["netsh", "wlan", "show", "interfaces"], text=True, timeout=5,
                creationflags=subprocess.CREATE_NO_WINDOW,
            ))
            key = "mac"
        else:
            rows = [_split_nmcli(line) for line in subprocess.check_output(
                ["nmcli", "-t", "-f", "IN-USE,DEVICE,SIGNAL,SSID", "dev", "wifi", "list", "--rescan", "no"],
                text=True, timeout=5,
            ).splitlines()]
            links = {r[1]: (r[3], int(r[2])) for r in rows
                     if len(r) == 4 and r[0].strip() == "*" and r[2].isdigit()}
            key = "name"
    except Exception:
        _log.debug("Wi-Fi link details unavailable", exc_info=True)  # non-fatal: columns show a dash
        return
    for a in wifi:
        if a.get(key) in links:
            a["ssid"], a["signal_pct"] = links[a[key]]

# "Channel" is translated on every localized Windows ("Kanal"/"Canal"/"Канал"/"通道"),
# so the channel has to be found by the untranslated shape of its VALUE: a field whose
# whole value is a bare integer. That shape is not unique, though — `show interfaces`
# also carries "Receive rate (Mbps) : 1201" and a "QoS ... : 0" pair, and Windows 11
# repeats the QoS pair inside every BSSID section of `show networks mode=bssid`. Bound
# the value to a real channel number and take the first survivor: netsh's field ORDER
# comes from its own code rather than the resource strings, so Channel always precedes
# the rate and QoS fields on every locale (RULE-WIN23).
_BARE_INT_FIELD_RE = re.compile(r"^[^:\n]+:\s*(\d+)\s*$", re.MULTILINE)
_MAX_WIFI_CHANNEL = 233     # 6 GHz tops out here; 2.4 GHz at 14, 5 GHz at 177
_BSSID_FIELD_RE = re.compile(r"BSSID \d+\s+:\s+([\da-fA-F:]{17})")
_SIGNAL_PCT_RE = re.compile(r":\s*(\d+)\s*%")


# "Band : 6 GHz" (Windows 11). The label is translated, the value is not. 6 GHz reuses
# the channel numbers of the other bands, so the number alone cannot tell them apart.
_BAND_FIELD_RE = re.compile(r":\s*(2[.,]4|5|6)\s*GHz\s*$", re.MULTILINE)


def _band_of(section: str, channel: int) -> str:
    """The band netsh states for a BSSID, else the one its channel number implies."""
    m = _BAND_FIELD_RE.search(section)
    return f"{m.group(1).replace(',', '.')}GHz" if m else _band_from_channel(channel)


def _first_channel(text: str) -> int:
    """Return the first plausible Wi-Fi channel in a netsh field block, else 0."""
    for value in _BARE_INT_FIELD_RE.findall(text):
        channel = int(value)
        if 1 <= channel <= _MAX_WIFI_CHANNEL:
            return channel
    return 0


def _channel_from_freq(freq_mhz: int) -> int:
    if 2412 <= freq_mhz <= 2484:
        if freq_mhz == 2484:
            return 14
        return (freq_mhz - 2412) // 5 + 1
    if 5170 <= freq_mhz <= 5895:
        return (freq_mhz - 5000) // 5
    if 5955 <= freq_mhz <= 7115:
        return (freq_mhz - 5950) // 5
    return 0


def _band_from_freq(freq_mhz: int) -> str:
    if 2400 <= freq_mhz <= 2500:
        return "2.4GHz"
    if 5150 <= freq_mhz <= 5900:
        return "5GHz"
    if 5925 <= freq_mhz <= 7125:
        return "6GHz"
    return "Unknown"


def _band_from_channel(ch: int) -> str:
    if 1 <= ch <= 14:
        return "2.4GHz"
    if 36 <= ch <= 177:
        return "5GHz"
    return "Unknown"


def _scan_windows() -> Tuple[List[NetworkInfo], str, int]:
    """Returns (networks, my_ssid, my_channel)."""
    networks: List[NetworkInfo] = []
    my_ssid = ""
    my_channel = 0
    try:
        raw = subprocess.check_output(
            ["netsh", "wlan", "show", "networks", "mode=bssid"],
            text=True, timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except Exception as exc:
        _log.debug("netsh wlan show networks failed", exc_info=True)
        raise WifiScanUnavailable(_netsh_failure(exc)) from exc

    # Get current connection
    try:
        connected_raw = subprocess.check_output(
            ["netsh", "wlan", "show", "interfaces"],
            text=True, timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        m = re.search(r"SSID\s+:\s+(.+)", connected_raw)
        if m:
            my_ssid = m.group(1).strip()
            # Channel follows SSID; searching from there keeps an all-digit SSID
            # ("SSID : 42") from being read as the channel.
            connected_raw = connected_raw[m.end():]
        my_channel = _first_channel(connected_raw)
    except Exception:
        _log.debug("netsh wlan show interfaces failed", exc_info=True)  # non-fatal

    # Parse network blocks
    blocks = re.split(r"SSID \d+ :", raw)[1:]
    for block in blocks:
        # Take only the first line for the SSID — strip CR so that CRLF output
        # from netsh on Windows doesn't let \s* consume the blank line and
        # capture the next field (e.g. "Network type : Infrastructure") as SSID.
        ssid = block.split("\n")[0].strip("\r").strip()

        # "Signal"/"Channel"/"Authentication" are translated on non-English Windows
        # ("Señal"/"Canal"/"Autenticación"), which left every AP at channel=0 and
        # the fallback 50% signal, silently disabling co-channel detection. Match
        # the untranslated value SHAPE instead: signal is the only "N%" field, and
        # channel is the only field whose value is a bare integer.
        #
        # Read each radio's fields from its OWN section rather than collecting them
        # with two whole-block findall()s paired to BSSIDs by list index. Index
        # pairing assumes exactly one match per BSSID, and Windows 11 emits a
        # "QoS ... : 0" pair inside every section — which has the bare-integer
        # channel shape — so from the second radio onward the channel came from a
        # QoS line. Measured on a real en-US machine: 7 of 10 BSSIDs read channel 0.
        # ``parts`` is [preamble, bssid1, section1, bssid2, section2, ...].
        parts = _BSSID_FIELD_RE.split(block)

        # WPS detection. UNCONFIRMED, and deliberately left as-is: no `netsh wlan show
        # networks mode=bssid` output we have ever captured contains a WPS field at all
        # (checked against real Windows 11 output), so this branch has no observed
        # trigger on any locale — including en-US. "Supported"/"Yes" are translated,
        # but replacing them with a structural matcher would mean inventing a field
        # format with no sample to check it against, and a false positive here puts a
        # fabricated WPS finding in a security report. Fix it when a real sample of the
        # field turns up, not before.
        wps = bool(re.search(r"WPS\s*:\s*Supported|WPS.*Yes", block, re.I))
        auth_m = re.search(r"Authentication\s*:\s*(.+)", block)
        if auth_m is None:
            # Localized label — fall back to the value, which netsh leaves in
            # English for the crypto suites. An open network's value IS
            # translated ("Abierta"/"Öppen"), so that case still yields "" —
            # same as today, no regression.
            auth_m = re.search(r":\s*((?:WPA|WEP|RSNA)[^\n]*)", block)
        auth = auth_m.group(1).strip() if auth_m else ""

        for i in range(1, len(parts) - 1, 2):
            bssid = parts[i]
            section = parts[i + 1]

            ch = _first_channel(section)
            sig_m = _SIGNAL_PCT_RE.search(section)
            sig_pct = int(sig_m.group(1)) if sig_m else 50
            # Convert Windows signal % to approximate dBm
            sig_dbm = int(sig_pct / 2) - 100

            net = NetworkInfo(
                ssid=ssid,
                bssid=bssid.lower(),
                channel=ch,
                signal_dbm=sig_dbm,
                band=_band_of(section, ch),
                # `ssid == ""` is the real signal — netsh emits an EMPTY value for a
                # suppressed SSID, not the words "Hidden Network". The English literal
                # is a belt-and-braces second test with no observed trigger on any
                # locale; left in place for the same reason as the WPS matcher above.
                is_hidden=(ssid == "" or ssid.lower() == "hidden network"),
                wps_enabled=wps,
                authentication=auth,
            )
            networks.append(net)

    return networks, my_ssid, my_channel


# airport -s: right-aligned SSID, then BSSID RSSI CHANNEL[,±1] HT CC SECURITY. SECURITY can
# be several words and the SSID can hold spaces or be blank, so anchor on the BSSID.
_AIRPORT_ROW_RE = re.compile(
    r"^\s*(.*?)\s*((?:[0-9a-f]{1,2}:){5}[0-9a-f]{1,2})\s+(-?\d+)\s+(\d+)\S*\s+\S+\s+\S+\s*(.*)$",
    re.IGNORECASE,
)


def _scan_macos() -> Tuple[List[NetworkInfo], str, int]:
    networks: List[NetworkInfo] = []
    my_ssid = ""
    my_channel = 0
    airport = (
        "/System/Library/PrivateFrameworks/Apple80211.framework"
        "/Versions/Current/Resources/airport"
    )
    try:
        raw = subprocess.check_output([airport, "-s"], text=True, timeout=15)
    except Exception as exc:
        _log.debug("airport -s failed", exc_info=True)
        raise WifiScanUnavailable(_MACOS_NO_TOOL) from exc

    try:
        info = subprocess.check_output([airport, "-I"], text=True, timeout=5)
        m = re.search(r"^\s*SSID:\s*(.+)$", info, re.MULTILINE)
        my_ssid = m.group(1).strip() if m else ""
        m = re.search(r"^\s*channel:\s*(\d+)", info, re.MULTILINE)
        my_channel = int(m.group(1)) if m else 0
    except Exception:
        _log.debug("airport -I failed", exc_info=True)  # non-fatal

    for line in raw.splitlines():
        m = _AIRPORT_ROW_RE.match(line)
        if not m:
            continue
        ssid, bssid, rssi, channel, security = m.groups()
        networks.append(NetworkInfo(
            ssid=ssid,
            bssid=":".join(o.zfill(2) for o in bssid.lower().split(":")),
            channel=int(channel),
            signal_dbm=int(rssi),
            band=_band_from_channel(int(channel)),
            is_hidden=(ssid == ""),
            authentication=security.strip(),
        ))

    if not networks and "deprecated" in raw.lower():
        # macOS 14.4 and later: the tool is still there, prints only this notice and exits 0.
        raise WifiScanUnavailable(_MACOS_NO_TOOL)
    return networks, my_ssid, my_channel


def _split_nmcli(line: str) -> List[str]:
    """Split one `nmcli -t` row. ":" separates fields; nmcli writes "\\:" inside a value."""
    fields, current, escaped = [], "", False
    for char in line:
        if escaped:
            current, escaped = current + char, False
        elif char == "\\":
            escaped = True
        elif char == ":":
            fields.append(current)
            current = ""
        else:
            current += char
    return fields + [current]


def _scan_linux() -> Tuple[List[NetworkInfo], str, int]:
    networks: List[NetworkInfo] = []
    my_ssid = ""
    my_channel = 0
    try:
        raw = subprocess.check_output(
            ["nmcli", "-t", "-f", "IN-USE,BSSID,SSID,CHAN,FREQ,SIGNAL,SECURITY", "dev", "wifi"],
            text=True, timeout=15,
        )
    except (FileNotFoundError, PermissionError) as exc:
        if snap() is not None:
            raise WifiScanUnavailable(f"A snap may not see which WiFi networks are around. {OUTSIDE_THE_SNAP}") from exc
        raise WifiScanUnavailable(
            "Listing WiFi networks needs NetworkManager (the nmcli command), which this Linux "
            "system does not have. Install NetworkManager to use this page."
        ) from exc
    except Exception:
        _log.debug("nmcli dev wifi failed", exc_info=True)  # non-fatal
        return networks, my_ssid, my_channel

    for line in raw.splitlines():
        parts = _split_nmcli(line)
        if len(parts) != 7:
            continue
        in_use, bssid, ssid, chan, freq, signal, security = parts
        try:
            ch = int(chan)
            freq_mhz = int(freq.split()[0])
            sig_dbm = int(int(signal) / 2) - 100
        except (ValueError, IndexError):
            _log.debug("nmcli row could not be parsed: %r", line, exc_info=True)
            continue
        if in_use.strip() == "*":
            my_ssid, my_channel = ssid, ch
        networks.append(NetworkInfo(
            ssid=ssid,
            bssid=bssid.lower(),
            channel=ch,
            signal_dbm=sig_dbm,
            band=_band_from_freq(freq_mhz),
            is_hidden=(ssid == "" or ssid == "--"),
            authentication=security,
        ))
    return networks, my_ssid, my_channel


# ---------------------------------------------------------------------------
# Main scan function
# ---------------------------------------------------------------------------

def _is_own_radio(net: NetworkInfo, own_bssids: set) -> bool:
    """True when `net` comes from the same access points as my own SSID.

    A hidden SSID with my hardware's vendor prefix is mesh backhaul. A named SSID must
    also match the middle of the address (a guest network differs only in the first or
    last octet): neighbours often have the same ISP router, so the vendor prefix alone
    hid their networks. Bit 0x02 marks a derived address and is ignored.
    """
    def _oui(bssid: str) -> str:
        try:
            return f"{int(bssid[:2], 16) & 0xFD:02x}{bssid[2:8]}"
        except ValueError:
            return bssid[:8]

    if net.is_hidden:
        return _oui(net.bssid) in {_oui(b) for b in own_bssids}
    return net.bssid[3:14] in {b[3:14] for b in own_bssids}


def scan() -> WifiScanResult:
    system = platform.system()

    try:
        if system == "Windows":
            nets, my_ssid, my_channel = _scan_windows()
        elif system == "Darwin":
            nets, my_ssid, my_channel = _scan_macos()
        else:
            nets, my_ssid, my_channel = _scan_linux()
    except WifiScanUnavailable as exc:
        return WifiScanResult(error=str(exc), plain_verdict=str(exc))

    result = WifiScanResult(my_ssid=my_ssid, my_channel=my_channel)

    if not nets:
        result.error = (
            "No WiFi networks found. Check that this PC has WiFi and that it is turned on, "
            "then scan again."
        )
        result.plain_verdict = result.error
        return result

    rogue_pat = re.compile("|".join(ROGUE_SSID_PATTERNS), re.IGNORECASE)

    own_bssids = {n.bssid for n in nets if my_ssid and n.ssid == my_ssid}
    # Channel numbers repeat across bands (6 GHz has a channel 1 and a channel 37 too),
    # so "my channel" is a number plus the band my own access point reports for it.
    my_band = next(
        (n.band for n in nets if n.bssid in own_bssids and n.channel == my_channel),
        _band_from_channel(my_channel),
    )

    for net in nets:
        # Setup SSID detection. The network this PC is on has been set up.
        if net.ssid != my_ssid and rogue_pat.search(net.ssid):
            net.is_rogue_ssid = True
            net.verdict = (
                f"'{net.ssid}' looks like a device waiting to be set up. If it is not yours "
                "or a neighbour's new device, do not connect to it. "
                f"Signal: {net.signal_dbm}dBm on channel {net.channel}."
            )

        # Co-channel interference (only flag if close in signal)
        if (
            my_channel and net.channel == my_channel and net.band == my_band
            and net.ssid != my_ssid
            and net.signal_dbm >= -70
            and not _is_own_radio(net, own_bssids)
        ):
            net.co_channel_conflict = True
            if not net.verdict:
                net.verdict = (
                    f"Co-channel interference: this {'hidden ' if net.is_hidden else ''}network "
                    f"is on your channel ({my_channel}) at {net.signal_dbm}dBm, "
                    "so the two share airtime and your WiFi can slow down when it is busy."
                )

        if not net.verdict:
            hidden_label = "[HIDDEN] " if net.is_hidden else ""
            net.verdict = (
                f"{hidden_label}SSID: '{net.ssid}', CH {net.channel} "
                f"({net.band}), {net.signal_dbm}dBm — no immediate threat."
            )

    result.networks = nets
    result.hidden_count = sum(1 for n in nets if n.is_hidden)
    result.rogue_count = sum(1 for n in nets if n.is_rogue_ssid)
    result.co_channel_count = sum(1 for n in nets if n.co_channel_conflict)
    result.wps_count = sum(1 for n in nets if n.wps_enabled)

    threats = []
    if result.co_channel_count:
        threats.append(
            f"{result.co_channel_count} network(s) causing co-channel interference on "
            f"your channel ({my_channel})"
        )

    if threats:
        result.plain_verdict = "WiFi issues found: " + ". ".join(threats) + "."
    elif my_channel:
        result.plain_verdict = (
            f"WiFi scan clean. {len(nets)} network(s) found. "
            "No co-channel interference detected."
        )
    else:
        result.plain_verdict = (
            f"{len(nets)} network(s) found. Channel interference was "
            "not checked, because this PC is not connected to WiFi."
        )
    if result.rogue_count:
        names = ", ".join(n.ssid for n in nets if n.is_rogue_ssid)
        result.plain_verdict += (
            f" {result.rogue_count} nearby device(s) waiting to be set up: {names}."
        )
    if result.hidden_count:
        # Stated, not counted as an issue: mesh backhaul and many routers hide an SSID.
        result.plain_verdict += (
            f" {result.hidden_count} hidden network(s) nearby, which is common."
        )

    # Collect connected clients (Windows only — other platforms skipped gracefully)
    result.connected_clients = _get_connected_clients()

    return result


# ── Connected client list ─────────────────────────────────────────────────────

def _get_connected_clients() -> List[ConnectedClient]:
    """
    Return devices currently associated to this machine's WiFi adapter.

    Windows:  `netsh wlan show hostednetwork` lists associated stations.
              Falls back to parsing ARP table filtered by WiFi subnet.
    macOS/Linux: returns empty list (requires hostapd access — out of scope
                 for a passive scanner).
    """
    clients: List[ConnectedClient] = []
    if platform.system() != "Windows":
        return clients
    try:
        raw = subprocess.check_output(
            ["netsh", "wlan", "show", "hostednetwork"],
            text=True, timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        # Parse associated stations (RULE-WIN23). The old gate was
        # `"Number of clients" in line or "Stations" in line` — both English, so the
        # client list came back EMPTY on every localized Windows.
        #
        # The structure is untranslated. A station row's FIRST token is the MAC:
        #     aa:bb:cc:dd:ee:01     Authenticated
        # while the hosted network's own BSSID always sits after a `label :` separator:
        #     BSSID                  : 02:1a:2b:3c:4d:5e
        # so anchoring the match to start-of-line both finds every station and excludes
        # the AP's own address — which a naive "grab every MAC-shaped token" fix would
        # wrongly report as a connected client.
        for line in raw.splitlines():
            m = re.match(
                r"([0-9a-fA-F]{2}(?:[:-][0-9a-fA-F]{2}){5})", line.strip()
            )
            if m:
                mac = m.group(1).replace("-", ":").lower()
                clients.append(ConnectedClient(mac=mac))
    except Exception:
        _log.debug("netsh wlan show hostednetwork failed", exc_info=True)  # non-fatal

    # Attempt to enrich with IPs from ARP cache
    if clients:
        try:
            arp_raw = subprocess.check_output(
                ["arp", "-a"], text=True, timeout=5,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            mac_to_ip: dict = {}
            for line in arp_raw.splitlines():
                m = re.search(r"(\d+\.\d+\.\d+\.\d+)\s+([\da-fA-F\-]{17})", line)
                if m:
                    ip  = m.group(1)
                    mac = m.group(2).replace("-", ":").lower()
                    mac_to_ip[mac] = ip
            for client in clients:
                client.ip = mac_to_ip.get(client.mac, "")
        except Exception:
            _log.debug("ARP enrichment of connected clients failed", exc_info=True)  # non-fatal

    return clients
