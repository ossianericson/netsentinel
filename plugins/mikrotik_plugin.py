"""
NetSentinel Hardware Plugin — MikroTik RouterOS
Library: routeros-api  (pip install routeros-api)
Tested:  with the real library against a simulated router (tests/_simulated_routers.py)
         routeros-api 0.21

Standalone test:
    python plugins/mikrotik_plugin.py

Add it on the Hardware page, which asks for the router's address, your user name (usually "admin") and
your password. API port 8728 must be enabled on the router (IP → Services → api).

Supports: hAP ax³, hAP ac², CCR2004, RB4011, Audience LTE6, and any device
          running RouterOS with the API service enabled.
"""

import ipaddress
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

# ── Configuration ─────────────────────────────────────────────────────────────
HARDWARE_NAME    = "MikroTik Router"
HARDWARE_TYPE    = "router"
HARDWARE_IP      = "192.168.88.1"
PYPI_PACKAGE     = "routeros-api"
USERNAME         = "admin"
API_PORT         = 8728
DESCRIPTION      = "MikroTik RouterOS — hAP, CCR, RB series; API service must be enabled (port 8728)"
CREDENTIAL_LABEL = "Password"


def _check_deps():
    try:
        import routeros_api  # noqa: F401
    except ImportError as exc:
        # Raise (never sys.exit) so get_status()/get_clients() catch this like any
        # other failure and classify it DEPS: via _fmt_err. PluginPollingWorker
        # treats a plugin's sys.exit() as a silent no-op poll (see its SystemExit
        # handler) — exiting here would report NO error at all to the user.
        raise ImportError("Missing dependency — run: pip install routeros-api") from exc


def _host() -> str:
    """Resolve the live device host (RULE-PL1): per-instance IP, env shim, then default."""
    return (globals().get("_NETSENTINEL_INSTANCE_IP")
            or os.environ.get("NETSENTINEL_PLUGIN_IP")
            or HARDWARE_IP)


def _load_password() -> str:
    host = _host()
    iid  = globals().get("_NETSENTINEL_INSTANCE_ID") or ""
    try:
        import keyring
        pw = None
        if iid:
            pw = keyring.get_password("NetSentinel/plugin", iid)
        if not pw:
            pw = keyring.get_password("NetSentinel/hardware", host)
        if pw:
            return pw
    except Exception:
        pass  # keyring unavailable — fall through to the message below
    raise _Problem(
        f"AUTH: No password saved for {host}. "
        "Enter it in the Hardware Hub password field and click Save."
    )


_cached_answers = None  # Per-poll cache — reset each exec_module call


def _fetch_all() -> tuple:
    """(addresses, leases, ARP entries): asked once per poll, on one connection that is closed again.

    A router only accepts so many API sessions; one left open at every poll would use them up.
    """
    global _cached_answers
    if _cached_answers is None:
        import routeros_api
        pool = routeros_api.RouterOsApiPool(
            _host(),
            username=USERNAME,
            password=_load_password(),
            port=API_PORT,
            plaintext_login=True,   # required for RouterOS >= 6.43
        )
        try:
            api = pool.get_api()
            _cached_answers = tuple(api.get_resource(path).get()
                                    for path in ("/ip/address", "/ip/dhcp-server/lease", "/ip/arp"))
        finally:
            pool.disconnect()
    return _cached_answers


def _wan_address(addresses: list) -> "str | None":
    """The address on the internet side: a public one, else one that another router handed out, else
    what is left without the address that this app talks to and the factory setting of the LAN."""
    found = []
    for entry in addresses:
        ip = entry.get("address", "").split("/")[0]
        if ip and ip != _host() and not ip.startswith("192.168.88"):
            found.append((ipaddress.ip_address(ip).is_private, entry.get("dynamic") != "true", ip))
    return min(found, key=lambda f: f[:2])[2] if found else None


# ── Plugin interface ──────────────────────────────────────────────────────────


class _Problem(RuntimeError):
    """A failure in this file's own words, prefix included: shown as it is."""


def _fmt_err(exc: Exception) -> str:
    """The failure in plain words, after the prefix that the app acts on: DEPS (library missing),
    AUTH (sign-in refused), NET (no answer), ERR (anything else).

    The exception's type and causes decide, the wording last: a connection error quotes the address
    it asked for, and "/login" in an address is no wrong password. Windows also translates that
    wording. For a refused sign-in the library's text is not shown: it can hold the password.
    """
    msg = str(exc)
    if isinstance(exc, _Problem):
        return msg
    if isinstance(exc, ImportError) or 'pip install' in msg:
        return 'DEPS: ' + msg
    kinds, cur = [], exc
    while cur is not None and len(kinds) < 10:
        kinds.append(type(cur).__name__)
        cur = cur.__cause__ or cur.__context__
    lm = msg.lower()
    status = getattr(getattr(exc, 'response', None), 'status_code', None)
    if status not in (401, 403) and (
            any(k in ('OSError', 'gaierror') or 'Connection' in k or 'Timeout' in k for k in kinds)
            or any(w in lm for w in ('refused', 'timed out', 'unreachable', 'no route', 'network is',
                                     'max retries exceeded'))):
        return f'NET: no answer from {_host()} ({type(exc).__name__})'
    if status in (401, 403) or any(w in lm for w in ('auth', 'password', 'login', '401', 'forbidden',
                                                     'wrong credential')):
        user = globals().get('USERNAME')
        return 'AUTH: the router refused ' + (f'user "{user}" with this password' if user else 'this password')
    return f'ERR: unexpected answer from {_host()} ({type(exc).__name__}: {msg})'


def _failure(exc: Exception) -> dict:
    """What went wrong and, after a refused sign-in, how many seconds to leave the router alone: it
    counts wrong passwords and makes everyone wait, its owner too."""
    error = _fmt_err(exc)
    return {"error": error, **({"try_again_after": 3600} if error.startswith("AUTH: the router refused") else {})}


def get_info() -> dict:
    return {
        "name":         HARDWARE_NAME,
        "type":         HARDWARE_TYPE,
        "ip":           _host(),
        "manufacturer": "MikroTik",
        "model":        "RouterOS",
    }


def get_status() -> dict:
    try:
        _check_deps()
        addresses, leases, _arp = _fetch_all()
        return {
            "wan_ip":            _wan_address(addresses),
            "connected_clients": len([l for l in leases if l.get("status") == "bound"]),
            "extra":             {},
        }
    except Exception as exc:
        return {
            "wan_ip": None, "uptime_sec": None, "download_mbps": None,
            "upload_mbps": None, "signal_dbm": None, "connected_clients": None,
            "extra": _failure(exc),
        }


def get_clients() -> list:
    try:
        _check_deps()
        _addresses, leases, arp_entries = _fetch_all()
        arp = {a["mac-address"]: a for a in arp_entries if "mac-address" in a}
        result = []
        for lease in leases:
            if lease.get("status") != "bound":
                continue
            mac  = lease.get("mac-address", "")
            ip   = lease.get("address", "") or arp.get(mac, {}).get("address", "")
            result.append({
                "ip":       ip,
                "mac":      mac,
                "hostname": lease.get("host-name", "") or lease.get("comment", ""),
                "band":     "",
            })
        return result
    except Exception:
        return []  # get_clients() failures are non-fatal — return empty, not an error


# ── Standalone test ───────────────────────────────────────────────────────────
if __name__ == "__main__" and "--netsentinel" not in sys.argv:
    print("=== Info ===");    print(json.dumps(get_info(), indent=2))
    print("\n=== Status ==="); print(json.dumps(get_status(), indent=2, default=str))
    print("\n=== Clients ==="); print(json.dumps(get_clients()[:5], indent=2))

# ── NetSentinel shim ──────────────────────────────────────────────────────────
if "--netsentinel" in sys.argv:
    import json as _json
    _info = {"name": HARDWARE_NAME, "type": HARDWARE_TYPE, "ip": HARDWARE_IP,
             "manufacturer": "MikroTik", "model": "RouterOS"}
    try:
        _status  = get_status()
        _clients = get_clients()
    except Exception as _exc:
        _status  = {"wan_ip": None, "uptime_sec": None, "download_mbps": None,
                    "upload_mbps": None, "signal_dbm": None, "connected_clients": None,
                    "extra": {"error": _fmt_err(_exc)}}
        _clients = []
    sys.stdout.write(_json.dumps({"info": _info, "status": _status, "clients": _clients},
                                 default=str) + "\n")
    sys.exit(0)
