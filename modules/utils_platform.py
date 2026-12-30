"""
IPv6 network scanning helpers — get_ipv6_devices(), ping_sweep_ipv6().

Extracted from modules/utils.py (S2-3 sprint split).
Both functions are re-exported from modules/utils for backwards compatibility.

Also web_engine_refuses_root(): what the web engine does with a start as root.
"""
import os
import platform
import re
import socket
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from modules import ping
from nethelper import netlink


def get_offenders_path() -> Path:
    """Locate offenders.json whether running from source or as a PyInstaller bundle."""
    if getattr(sys, "frozen", False):
        base = Path(sys._MEIPASS)  # type: ignore[attr-defined]
    else:
        base = Path(__file__).parent.parent
    return base / "offenders.json"


def web_engine_refuses_root() -> bool:
    """True where opening a web view would end the whole program.

    Chromium does not start as root on Linux: it prints a line and exits, and the app never learns
    about it. Only with its sandbox switched off on purpose, through Qt's variable, does it go on.
    """
    return (sys.platform.startswith("linux") and os.geteuid() == 0
            and os.environ.get("QTWEBENGINE_DISABLE_SANDBOX") != "1")


_NDP_STATES = {"R": "REACHABLE", "S": "STALE", "D": "DELAY", "P": "PROBE", "N": "NOSTATE"}


def _is_neighbour_device(ip6: str, mac: str) -> bool:
    """False for multicast groups (ff02::…, 33:33:…) and unresolved all-zero entries."""
    octets = mac.split(":")
    return not ip6.lower().startswith("ff") and not int(octets[0], 16) & 1 and any(
        int(o, 16) for o in octets)


def _parse_neighbour_line(system: str, line: str) -> Optional[dict]:
    """One row of netsh / ip neigh / ndp output as {ip6, mac, state}, or None."""
    parts = line.split()
    if len(parts) < 3 or ":" not in parts[0]:
        return None
    ip6 = parts[0].split("%")[0]
    mac_at = next((i for i, p in enumerate(parts) if i and re.fullmatch(
        r"([0-9a-f]{1,2}[:-]){5}[0-9a-f]{1,2}", p, re.IGNORECASE)), None)
    if mac_at is None:
        return None
    mac = ":".join(o.zfill(2) for o in re.split("[:-]", parts[mac_at].lower()))
    rest = parts[mac_at + 1:]
    if system == "Windows":
        state = " ".join(rest)                         # "Stale (Router)" is two words
    elif system == "Darwin":                           # Netif Expire St Flgs Prbs
        if len(rest) < 3 or rest[1] == "permanent":    # permanent = this Mac itself
            return None
        state = _NDP_STATES.get(rest[2], rest[2]) + (" (Router)" if "R" in rest[3:] else "")
    else:                                              # [router] [extern_learn] STATE
        state = (rest[-1] if rest else "") + (" (Router)" if "router" in rest else "")
    return {"ip6": ip6, "mac": mac, "state": state}


def _neighbour_rows(system: str, extra: dict) -> List[dict]:
    """Every entry of the neighbour table as {ip6, mac, state}. Linux: asked of the kernel, because a snap may not
    start `ip`, which says the same."""
    if system == "Linux":
        try:
            return [{"ip6": n.address, "mac": n.mac, "state": n.state + (" (Router)" if n.router else "")}
                    for n in netlink.neighbours6()]
        except OSError:
            pass  # a sandbox that forbids the question: then the command
    cmd = {
        "Windows": ["netsh", "interface", "ipv6", "show", "neighbors"],
        "Darwin":  ["ndp", "-an"],
    }.get(system, ["ip", "-6", "neigh", "show"])
    raw = subprocess.check_output(cmd, text=True, timeout=10, **extra)
    return [dev for dev in (_parse_neighbour_line(system, line) for line in raw.splitlines()) if dev]


def _link_local_on_linux() -> List[tuple]:
    """(adapter, "fe80::…%adapter") of this PC."""
    try:
        links = netlink.links()
        found = [(links[a.link].name, a.address) for a in netlink.addresses(socket.AF_INET6) if a.link in links]
    except OSError:
        raw = subprocess.check_output(["ip", "-6", "-o", "addr", "show"], text=True, timeout=10)
        found = re.findall(r"^\d+:\s+(\S+)\s+inet6\s+([0-9a-f:]+)/", raw, re.MULTILINE | re.IGNORECASE)
    return [(name, f"{address.lower()}%{name}") for name, address in found if address.lower().startswith("fe80:")]


def get_ipv6_devices() -> List[dict]:
    """
    Read the IPv6 neighbour cache and return link-local and global devices.
    Returns list of dicts: {ip6, mac, state}.
    Does not require admin — reads the OS neighbour table.
    """
    system = platform.system()
    extra: dict = {"creationflags": subprocess.CREATE_NO_WINDOW} if system == "Windows" else {}
    devices: List[dict] = []
    seen: set = set()

    try:
        for dev in _neighbour_rows(system, extra):
            if dev["ip6"] not in seen and _is_neighbour_device(dev["ip6"], dev["mac"]):
                seen.add(dev["ip6"])
                devices.append(dev)
    except Exception:
        pass  # non-fatal
    return devices


def ping_sweep_ipv6(progress_cb=None) -> List[dict]:
    """
    Discover IPv6 devices on the local link-local segment.

    Strategy:
      1. Read the OS neighbour cache via get_ipv6_devices() (no admin needed).
      2. Enumerate every active network interface that has a link-local IPv6
         address, then concurrently ping every address in the fe80::/10 range
         that is likely reachable.
      3. After the sweep re-reads the neighbour cache to capture newly learned
         MACs and states.
      4. Deduplicates by ip6 and returns a merged list with source="cache" or
         source="active".

    Returns list of dicts: {ip6, mac, state, source}.
    Does NOT require admin on Windows.
    """
    import concurrent.futures as _cf

    system = platform.system()
    extra: dict = {"creationflags": subprocess.CREATE_NO_WINDOW} if system == "Windows" else {}

    if progress_cb:
        progress_cb("IPv6: reading neighbour cache…")
    cache_devices = get_ipv6_devices()
    results: List[dict] = [dict(d, source="cache") for d in cache_devices]
    seen_ip6: set = {d["ip6"] for d in cache_devices}

    iface_addrs: List[tuple] = []
    try:
        if system == "Windows":
            raw = subprocess.check_output(
                ["netsh", "interface", "ipv6", "show", "addresses"],
                text=True, timeout=10, **extra,
            )
            current_iface = None
            for line in raw.splitlines():
                # "Interface 12: Ethernet" is "Interfaz"/"Gränssnitt" elsewhere, so
                # match the untranslated shape (<word> <index>: <name>) rather than
                # the word. Without this, no link-local interface was ever found and
                # the IPv6 active sweep was skipped entirely on localized Windows.
                m_iface = re.search(r"^\s*\S+\s+\d+:\s+(.+)$", line)
                if m_iface:
                    current_iface = m_iface.group(1).strip()
                m_addr = re.search(r"(fe80::[0-9a-f:%]+)", line, re.IGNORECASE)
                if m_addr and current_iface:
                    iface_addrs.append((current_iface, m_addr.group(1).lower()))
        elif system == "Linux":
            iface_addrs = _link_local_on_linux()
    except Exception:
        pass  # non-fatal

    if not iface_addrs:
        if progress_cb:
            progress_cb("IPv6: no link-local interfaces found, using cache only.")
        return results

    targets_per_iface: List[tuple] = []
    for iface_name, local_addr in iface_addrs:
        scope_id = local_addr.split("%")[1] if "%" in local_addr else iface_name
        targets_per_iface.append((f"ff02::1%{scope_id}", iface_name))
        for suffix in range(1, 0x100):
            targets_per_iface.append((f"fe80::{suffix:x}%{scope_id}", iface_name))

    total = len(targets_per_iface)
    done_count = [0]

    def _ping6(target_iface: tuple) -> None:
        target, _iface = target_iface
        try:
            if system == "Windows":
                subprocess.run(
                    ["ping", "-6", "-n", "1", "-w", "300", target],
                    capture_output=True, timeout=2, **extra,
                )
            else:
                ping.run(["-c", "1", "-W", "1", target], timeout=2, program="ping6")
        except Exception:
            pass  # non-fatal
        finally:
            done_count[0] += 1
            if progress_cb and done_count[0] % 64 == 0:
                progress_cb(f"IPv6 sweep: {done_count[0]}/{total} probes sent…")

    if progress_cb:
        progress_cb(f"IPv6: active sweep across {len(iface_addrs)} interface(s)…")

    with _cf.ThreadPoolExecutor(max_workers=64) as ex:
        list(ex.map(_ping6, targets_per_iface))

    if progress_cb:
        progress_cb("IPv6: re-reading neighbour cache after sweep…")
    fresh = get_ipv6_devices()
    for d in fresh:
        if d["ip6"] not in seen_ip6:
            seen_ip6.add(d["ip6"])
            results.append(dict(d, source="active"))
        else:
            for existing in results:
                if existing["ip6"] == d["ip6"]:
                    if d.get("state", "").upper().startswith("REACHABLE"):
                        existing["state"] = d["state"]
                    break

    if progress_cb:
        progress_cb(f"IPv6: found {len(results)} device(s).")
    return results
