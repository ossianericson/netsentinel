"""
Shared utilities: admin-privilege detection, path helpers,
network-cache flushing, subnet ping sweep, and device baseline management.

Network-info functions (get_network_info, get_dhcp_info, get_interface_details)
live in modules/utils_net.py and are re-exported here for backwards compatibility.

IPv6 scanning functions (get_ipv6_devices, ping_sweep_ipv6) live in
modules/utils_platform.py and are re-exported here for backwards compatibility.

This module is also the canonical entry point for the vendor lookup, hostname
resolver, and device classifier helpers (lookup_vendor, resolve, resolve_batch,
classify, classify_device, classify_with_evidence) — re-exported below.
"""
import concurrent.futures
import os
import platform
import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import List, Optional, Tuple

# Backwards-compatible re-exports (do not remove — callers import from here)
from modules import ping
from modules.app_paths import appimage, get_app_data_dir, program_files_roots, snap, write_whole  # noqa: F401  (RULE 23; leaf module, RULE-LINT5)
from modules.utils_net import get_network_info, get_dhcp_info, get_interface_details  # noqa: F401
from modules.utils_platform import get_ipv6_devices, ping_sweep_ipv6, get_offenders_path  # noqa: F401

# Canonical re-exports for lookup/resolver/classifier helpers (do not remove).
from modules.mac_lookup import lookup_vendor  # noqa: F401
from modules.name_resolver import ResolvedName, resolve, resolve_batch, rdns  # noqa: F401
from modules.device_classifier import (  # noqa: F401
    classify, classify_device, classify_with_evidence, classify_registry_first,
)

# Explicit re-export list so CodeQL recognises these as intentional re-exports.
__all__ = [
    "get_network_info", "get_dhcp_info", "get_interface_details",
    "get_ipv6_devices", "ping_sweep_ipv6", "get_offenders_path",
    "lookup_vendor",
    "ResolvedName", "resolve", "resolve_batch", "rdns",
    "classify", "classify_device", "classify_with_evidence", "classify_registry_first",
    "APPMODEL_ERROR_NO_PACKAGE", "CHANNELS",
]


def is_admin() -> bool:
    """Return True if the process has administrator / root privileges."""
    system = platform.system()
    try:
        if system == "Windows":
            import ctypes
            return ctypes.windll.shell32.IsUserAnAdmin() != 0
        else:
            return os.getuid() == 0
    except Exception:
        return False


_is_store_app_cache: list = []

ERROR_INSUFFICIENT_BUFFER = 122     # packaged — buffer too small to hold the name
APPMODEL_ERROR_NO_PACKAGE = 15700   # not packaged — no identity for this process


def package_family_name_status() -> int:
    """Raw GetPackageFamilyName() return code for the current process.

    Split out from is_store_app() so the syscall itself can be asserted. The
    boolean form collapses "not packaged" (15700) and "the call never actually
    ran" (e.g. 6, ERROR_INVALID_HANDLE) into the same False — which is exactly
    how a permanently-False is_store_app() shipped in v2.1.33.

    restype/argtypes are mandatory here, not decoration: ctypes defaults an
    undeclared return value to a 32-bit C int, which truncates
    GetCurrentProcess()'s (HANDLE)-1 pseudo-handle to 0x00000000FFFFFFFF on
    Win64. GetPackageFamilyName then rejects it with ERROR_INVALID_HANDLE (6)
    before ever inspecting package identity, so it can never return 122 and
    is_store_app() answers False even inside the real MSIX package.
    """
    import ctypes

    # A local WinDLL handle, NOT ctypes.windll.kernel32 — assigning argtypes to
    # the cached global function objects would mutate them for every other
    # caller in the process.
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetCurrentProcess.restype = ctypes.c_void_p
    k32.GetCurrentProcess.argtypes = []
    k32.GetPackageFamilyName.restype = ctypes.c_long
    k32.GetPackageFamilyName.argtypes = [
        ctypes.c_void_p,                  # HANDLE  hProcess
        ctypes.POINTER(ctypes.c_uint32),  # UINT32 *packageFamilyNameLength
        ctypes.c_wchar_p,                 # PWSTR   packageFamilyName
    ]
    buf_len = ctypes.c_uint32(0)
    return k32.GetPackageFamilyName(k32.GetCurrentProcess(), ctypes.byref(buf_len), None)


def is_store_app() -> bool:
    """Return True when running inside a Windows Store MSIX package (AppContainer).

    Uses GetPackageFamilyName(): returns ERROR_INSUFFICIENT_BUFFER (122) when
    the process is packaged, APPMODEL_ERROR_NO_PACKAGE (15700) when it is not.
    Cached after first call — the result never changes within a process lifetime.
    Always returns False on non-Windows platforms.
    """
    if _is_store_app_cache:
        return _is_store_app_cache[0]
    result = False
    if platform.system() == "Windows":
        try:
            result = (package_family_name_status() == ERROR_INSUFFICIENT_BUFFER)
        except Exception:
            result = False
    _is_store_app_cache.append(result)
    return result


#: Every install channel that install_channel() is willing to claim.
#:
#: Note what is absent. The plan for this work expected winget, Inno and portable
#: to be separable, but `.github/winget/NetSentinel.NetSentinel.installer.yaml`
#: declares `InstallerType: inno` and points at the same `NetSentinel-Setup` exe a
#: direct download runs — so a winget install and a hand-run installer produce the
#: same files in the same `{autopf}` directory with the same uninstall entry.
#: Reporting "winget" would be a guess wearing a measurement's clothes, which is
#: the habit this entire workstream exists to break.
CHANNELS = ("source", "store", "installed", "appimage", "snap", "portable")


def install_channel() -> str:
    """Which of `CHANNELS` this build came from.

    Worth carrying because the channels fail in different ways: a Store MSIX runs
    in an AppContainer with a virtualized registry and a read-only install
    directory, while a portable copy may be running from a folder — or a USB
    stick — the user can write to. "It crashed on launch" is a different claim in
    each, and the crash logs look identical.
    """
    if not getattr(sys, "frozen", False):
        return "source"

    try:
        if is_store_app():
            return "store"
    except Exception:
        pass  # identity probe failed; fall through to the path check rather than lose the field

    if appimage() is not None:
        return "appimage"
    if snap() is not None:
        return "snap"
    try:
        exe = os.path.normcase(os.path.abspath(sys.executable))
    except Exception:
        return "portable"  # no resolvable path: the weaker claim is the honest one
    for root in program_files_roots():
        if exe.startswith(root + os.sep):
            return "installed"
    return "portable"


MS_STORE_PRODUCT_ID = "9NZ124C7HJWS"   # apps.microsoft.com/detail/9NZ124C7HJWS (matches README)


def store_update_url() -> str:
    """Deep link that opens this app's Microsoft Store page (Update button appears there)."""
    return f"ms-windows-store://pdp/?productid={MS_STORE_PRODUCT_ID}"


def review_url() -> str:
    """Where this build's users can leave a review: the Store, or GitHub Discussions."""
    if is_store_app():
        return f"ms-windows-store://review/?ProductId={MS_STORE_PRODUCT_ID}"
    return "https://github.com/ossianericson/netsentinel/discussions"


# ── Npcap / libpcap detection ─────────────────────────────────────────────────

def is_npcap_available() -> bool:
    """
    Return True if the driver that listening to the network needs is installed.

    Windows  — checks the Npcap registry installation key (instantaneous).
    macOS    — asks the system for its libpcap.
    Linux    — always: the kernel does it itself. What is needed there is a right (modules/capture.py).

    Cached after first call so repeated page-builds are free.
    """
    return _npcap_available()


_npcap_cache: list = []


def _npcap_available() -> bool:
    if _npcap_cache:
        return _npcap_cache[0]

    system = platform.system()
    try:
        if system == "Windows":
            import winreg
            winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Npcap",
                access=winreg.KEY_READ | winreg.KEY_WOW64_32KEY,
            ).Close()
            result = True
        elif system == "Darwin":
            # Not by a look into /usr/lib: since macOS 11 the system's libraries are no files any more.
            from nethelper import link_pcap
            result = bool(link_pcap.library_paths())
        else:
            result = True
    except Exception:
        result = False

    _npcap_cache.append(result)
    return result


# get_app_data_dir() now lives in modules/app_paths.py (re-exported above).


# ── Network-cache flushing ────────────────────────────────────────────────────

def flush_network_caches() -> List[Tuple[str, bool]]:
    """
    Flush DNS resolver cache, ARP table and IPv6 neighbour cache.
    Returns list of (label, success) tuples.
    """
    system = platform.system()
    if system == "Windows":
        _si = subprocess.STARTUPINFO()
        _si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        _si.wShowWindow = 0  # SW_HIDE
        extra: dict = {"creationflags": subprocess.CREATE_NO_WINDOW, "startupinfo": _si}
    else:
        extra = {}
    results: List[Tuple[str, bool]] = []

    if system == "Windows":
        commands: List[Tuple[str, List[str]]] = [
            ("Flush DNS cache",         ["ipconfig", "/flushdns"]),
            ("Clear ARP table",         ["arp", "-d", "*"]),
            ("Clear IPv6 neighbours",   ["netsh", "interface", "ipv6", "delete", "neighbors"]),
        ]
    elif system == "Darwin":
        commands = [
            ("Flush DNS cache",         ["dscacheutil", "-flushcache"]),
            ("Restart mDNSResponder",   ["killall", "-HUP", "mDNSResponder"]),
            ("Clear ARP table",         ["arp", "-d", "-a"]),
        ]
    else:
        commands = [
            ("Clear ARP/neigh table",   ["ip", "-s", "-s", "neigh", "flush", "all"]),
            ("Flush systemd DNS cache", ["resolvectl", "flush-caches"]),
        ]

    for label, cmd in commands:
        try:
            subprocess.run(cmd, timeout=6, capture_output=True, **extra)
            results.append((label, True))
        except Exception:
            results.append((label, False))
    return results


# ── Local-IP helper ───────────────────────────────────────────────────────────

def get_local_ip() -> str:
    """Return the primary local (non-loopback) IPv4 address via UDP trick."""
    from modules.probe_settings import load_probe_settings
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((load_probe_settings().route_reference, 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


# ── Subnet ping sweep ─────────────────────────────────────────────────────────

def ping_sweep_subnet(local_ip: str, progress_cb=None,
                      stop_event: Optional[threading.Event] = None) -> List[str]:
    """
    Concurrently ping all 254 hosts in the /24 that contains *local_ip*.

    Primary purpose: populate the OS ARP table so a subsequent 'arp -a'
    shows every live device, not just those already in the stale cache.
    Returns a list of IPs that responded.

    *stop_event*: once set, hosts not yet pinged are skipped without starting a
    process, so a caller shutting down waits only for the pings already in flight.
    """
    system = platform.system()
    parts = local_ip.split(".")
    if len(parts) != 4:
        return []
    prefix = ".".join(parts[:3])
    hosts = [f"{prefix}.{i}" for i in range(1, 255)]
    if system == "Windows":
        _si = subprocess.STARTUPINFO()
        _si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        _si.wShowWindow = 0
        extra: dict = {"creationflags": subprocess.CREATE_NO_WINDOW, "startupinfo": _si}
    else:
        extra = {}
    responsive: List[str] = []
    _lock = threading.Lock()
    done_count = [0]

    def _ping(ip: str) -> Tuple[str, bool]:
        if stop_event is not None and stop_event.is_set():
            return ip, False
        try:
            if system == "Windows":
                r = subprocess.run(
                    ["ping", "-n", "1", "-w", "300", ip],
                    capture_output=True, timeout=2, **extra,
                )
            else:
                return ip, ping.run(["-c", "1", "-W", "1", ip], timeout=2).returncode == 0
            return ip, r.returncode == 0
        except Exception:
            return ip, False
        finally:
            with _lock:
                done_count[0] += 1
                _count = done_count[0]
            if progress_cb and _count % 30 == 0:
                progress_cb(f"Ping sweep: {_count}/{len(hosts)} hosts…")

    with concurrent.futures.ThreadPoolExecutor(max_workers=32) as ex:
        for ip, alive in ex.map(_ping, hosts):
            if alive:
                responsive.append(ip)
    return responsive


# ── Wake-on-LAN ────────────────────────────────────────────────────────────

def send_wol(mac: str, broadcast: str = "255.255.255.255") -> bool:
    """
    Send a Wake-on-LAN magic packet to the given MAC address.
    mac can be in any of: aa:bb:cc:dd:ee:ff, aa-bb-cc-dd-ee-ff, aabbccddeeff.
    Returns True on success, False on failure.
    """
    try:
        mac_clean = mac.replace(":", "").replace("-", "").replace(".", "")
        if len(mac_clean) != 12:
            return False
        mac_bytes = bytes.fromhex(mac_clean)
        packet = b"\xff" * 6 + mac_bytes * 16
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.sendto(packet, (broadcast, 9))
        return True
    except Exception:
        return False


# ── Device baseline (new-device detection) ──────────────────────────────────

def _baseline_path() -> Path:
    p = get_app_data_dir()
    p.mkdir(parents=True, exist_ok=True)
    return p / "device_baseline.json"


def load_device_baseline() -> dict:
    """
    Return {mac: {ip, hostname, vendor, first_seen, last_seen}} from the
    persistent baseline file.  Returns empty dict if none exists.
    """
    import json
    try:
        return json.loads(_baseline_path().read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_device_baseline(baseline: dict) -> None:
    """Write the baseline dict back to disk."""
    import json
    try:
        write_whole(_baseline_path(), json.dumps(baseline, indent=2, ensure_ascii=False))
    except Exception:
        pass  # non-fatal


def diff_devices_against_baseline(
    devices: List[dict],
    baseline: dict,
) -> List[dict]:
    """
    Compare a list of scan device dicts against the saved baseline.
    Returns a list of *new* devices (MAC not in baseline).
    Also updates last_seen for known devices and adds new ones.
    Each device dict must have at least keys: mac, ip, hostname, vendor.
    """
    import time as _time
    now = _time.strftime("%Y-%m-%dT%H:%M:%S")
    new_devices: List[dict] = []
    for d in devices:
        mac = (d.get("mac") or "").lower().strip()
        if not mac:
            continue
        if mac not in baseline:
            baseline[mac] = {
                "ip":         d.get("ip", ""),
                "hostname":   d.get("hostname", ""),
                "vendor":     d.get("vendor", ""),
                "first_seen": now,
                "last_seen":  now,
            }
            new_devices.append(d)
        else:
            baseline[mac]["last_seen"] = now
            baseline[mac]["ip"] = d.get("ip", baseline[mac]["ip"])
    return new_devices


# ── CIDR range ping sweep ─────────────────────────────────────────────────────

def ping_sweep_cidr(cidr: str, progress_cb=None) -> List[str]:
    """
    Ping sweep a CIDR range (e.g. '192.168.2.0/24', '10.0.0.0/22').
    Returns a list of responding IPs.
    Limited to /16 or smaller to avoid accidental huge sweeps.
    """
    import ipaddress as _ip
    try:
        network = _ip.ip_network(cidr, strict=False)
    except ValueError as exc:
        if progress_cb:
            progress_cb(f"Invalid CIDR '{cidr}': {exc}")
        return []

    if network.num_addresses > 65536:
        if progress_cb:
            progress_cb(f"Range {cidr} is too large (>{65536} hosts). Use /16 or smaller.")
        return []

    hosts_list = [str(h) for h in network.hosts()]
    if progress_cb:
        progress_cb(f"CIDR sweep: pinging {len(hosts_list)} hosts in {cidr}…")

    system = platform.system()
    extra: dict = {"creationflags": subprocess.CREATE_NO_WINDOW} if system == "Windows" else {}
    responsive: List[str] = []
    _lock = threading.Lock()
    done_count = [0]

    def _ping(ip: str) -> Tuple[str, bool]:
        try:
            if system == "Windows":
                r = subprocess.run(
                    ["ping", "-n", "1", "-w", "300", ip],
                    capture_output=True, timeout=2, **extra,
                )
            else:
                return ip, ping.run(["-c", "1", "-W", "1", ip], timeout=2).returncode == 0
            return ip, r.returncode == 0
        except Exception:
            return ip, False
        finally:
            with _lock:
                done_count[0] += 1
                _count = done_count[0]
            if progress_cb and _count % 50 == 0:
                progress_cb(f"CIDR sweep: {_count}/{len(hosts_list)} done…")

    with concurrent.futures.ThreadPoolExecutor(max_workers=32) as ex:
        for ip, alive in ex.map(_ping, hosts_list):
            if alive:
                responsive.append(ip)

    if progress_cb:
        progress_cb(f"CIDR sweep done: {len(responsive)} hosts responded in {cidr}.")
    return responsive
