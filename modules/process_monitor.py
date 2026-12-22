"""
modules/process_monitor.py — Process-to-Socket Mapping
========================================================
Maps every active TCP/UDP connection on the local machine to the owning
Windows process (exe name + path) and names the country of the remote IP.

Key function
------------
    snapshot() -> List[Connection]

No admin privileges are required for own-user connections.
Remote-process connections (SYSTEM, other users) return the PID only when
the process object cannot be opened; this is expected and handled gracefully.

The country comes from the GeoLite2 file on this PC, when installed. No address is sent
anywhere.
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass

try:
    import psutil
    _PSUTIL_OK = True
except ImportError:
    _PSUTIL_OK = False

# ── Dataclasses ───────────────────────────────────────────────────────────────

@dataclass
class Connection:
    pid:          int
    exe_name:     str          # e.g. "chrome.exe"  or  "<unknown>"
    exe_path:     str          # full path or ""
    proto:        str          # "TCP" | "UDP"
    local_addr:   str          # "127.0.0.1:54321"
    remote_addr:  str          # "142.250.74.46:443" or ""
    remote_ip:    str          # bare IP or ""
    remote_port:  int          # 0 if unavailable
    status:       str          # "ESTABLISHED" | "LISTEN" | "TIME_WAIT" | …
    country:      str = ""     # filled by geo-lookup, "" until enriched
    city:         str = ""
    flag:         str = ""     # 2-char country code, e.g. "US"
    is_local:     bool = False # True if remote is RFC-1918 / loopback


def _is_private(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip).is_private
    except ValueError:
        return False


def _addr(ip: str, port: int) -> str:
    """"1.2.3.4:443" or "[2606:4700::1]:443" — IPv6 needs brackets to tell the port apart."""
    return f"[{ip}]:{port}" if ":" in ip else f"{ip}:{port}"


def _fill_country_offline(conns: list[Connection]) -> None:
    """Country from the GeoLite2 file on this PC, when installed. Sends nothing out."""
    from modules.geo_locator import get_locator
    locator = get_locator()
    if not locator.is_available:
        return
    for conn in conns:
        if conn.remote_ip and not conn.is_local and not conn.country:
            geo = locator.lookup(conn.remote_ip)
            conn.country, conn.city, conn.flag = geo.country_name, geo.city, geo.country


# ── Core snapshot function ────────────────────────────────────────────────────

def snapshot(
    include_listen: bool = False,
) -> list[Connection]:
    """
    Return a list of active connections from the local machine.

    Parameters
    ----------
    include_listen  : include LISTEN/BOUND sockets (default False)
    """
    if not _PSUTIL_OK:
        return []

    # Build PID → process info map upfront (one pass, much faster than
    # calling psutil.Process() per connection)
    pid_info: dict[int, tuple[str, str]] = {}   # pid -> (name, exe)
    for proc in psutil.process_iter(["pid", "name", "exe"]):
        try:
            info = proc.info
            pid_info[info["pid"]] = (
                info.get("name") or "<unknown>",
                info.get("exe")  or "",
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass  # non-fatal

    results: list[Connection] = []

    # Normalise both collection paths into (pid, conn) pairs up front.
    # psutil.net_connections() returns sconn objects that carry .pid;
    # proc.connections() returns pconn objects with no .pid attribute.
    conn_pid_pairs: list[tuple[int, object]] = []
    try:
        for c in psutil.net_connections(kind="inet"):
            conn_pid_pairs.append((c.pid or 0, c))
    except psutil.AccessDenied:
        # On Windows/macOS, non-admin cannot enumerate all-user connections;
        # fall back to per-process iteration which only gives own-user sockets.
        for proc in psutil.process_iter(["pid"]):
            try:
                p_pid = proc.info["pid"] or 0
                for c in proc.net_connections(kind="inet"):
                    conn_pid_pairs.append((p_pid, c))
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass  # non-fatal

    seen: set[tuple] = set()

    for c_pid, c in conn_pid_pairs:
        status = (c.status or "").upper()

        # Filter out waiting sockets unless requested. UDP has no states (always NONE), so
        # it counts as waiting only while it has no remote side.
        if not include_listen and not c.raddr and status in ("LISTEN", "NONE", ""):
            continue

        # Build address strings
        local  = _addr(c.laddr.ip, c.laddr.port) if c.laddr else ""
        remote_ip   = c.raddr.ip   if c.raddr else ""
        remote_port = c.raddr.port if c.raddr else 0
        remote = _addr(remote_ip, remote_port) if remote_ip else ""

        # Dedup by (proto, local, remote, pid)
        proto = "UDP" if c.type == socket.SOCK_DGRAM else "TCP"
        key   = (proto, local, remote, c_pid)
        if key in seen:
            continue
        seen.add(key)

        pid = c_pid
        exe_name, exe_path = pid_info.get(pid, ("<unknown>", ""))

        conn = Connection(
            pid=pid,
            exe_name=exe_name,
            exe_path=exe_path,
            proto=proto,
            local_addr=local,
            remote_addr=remote,
            remote_ip=remote_ip,
            remote_port=remote_port,
            status=status,
            is_local=_is_private(remote_ip) if remote_ip else False,
        )
        results.append(conn)

    _fill_country_offline(results)

    # Sort: established first, then by exe name
    results.sort(key=lambda c: (0 if c.status == "ESTABLISHED" else 1,
                                c.exe_name.lower()))
    return results


def is_available() -> bool:
    return _PSUTIL_OK
