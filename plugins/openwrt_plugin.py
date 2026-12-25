"""
NetSentinel Hardware Plugin — OpenWrt / LEDE
Library: openwrt-luci-rpc  (pip install openwrt-luci-rpc)
Tested:  with the real library against a simulated router (tests/_simulated_routers.py)
         openwrt-luci-rpc 1.1.17

Standalone test:
    python plugins/openwrt_plugin.py

Add it on the Hardware page, which asks for the router's address, your user name (usually "root") and
your password. The LuCI web interface must be reachable at http://HARDWARE_IP (port 80), and the router
needs one more package: luci-mod-rpc (System > Software).

Supports: any router running OpenWrt 18.06+ or LEDE with LuCI installed.
"""

import ipaddress
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

# ── Configuration ─────────────────────────────────────────────────────────────
HARDWARE_NAME    = "OpenWrt Router"
HARDWARE_TYPE    = "router"
HARDWARE_IP      = "192.168.1.1"
USERNAME         = "root"
PYPI_PACKAGE     = "openwrt-luci-rpc"
DESCRIPTION      = "OpenWrt / LEDE routers with LuCI web interface — the router needs the package luci-mod-rpc"
CREDENTIAL_LABEL = "Password"


def _check_deps():
    try:
        # Same `from ... import` spelling used later for the real client --
        # a plain `import openwrt_luci_rpc` here would collide with that
        # (CodeQL py/import-and-import-from, RULE-LINT5).
        from openwrt_luci_rpc import OpenWrtRpc  # noqa: F401
    except ImportError as exc:
        # Raise (never sys.exit) so get_status()/get_clients() catch this like any
        # other failure and classify it DEPS: via _fmt_err. PluginPollingWorker
        # treats a plugin's sys.exit() as a silent no-op poll (see its SystemExit
        # handler) — exiting here would report NO error at all to the user.
        raise ImportError("Missing dependency — run: pip install openwrt-luci-rpc") from exc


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


_cached_devices = None  # Per-poll cache — reset each exec_module call


def _is_at_home(device) -> bool:
    """Not gone, and not on the internet side: the provider's own router is in the same table."""
    gone = (getattr(device, "failed", False) or getattr(device, "incomplete", False)
            or device.mac == "00:00:00:00:00:00")
    return not gone and ipaddress.ip_address(device.ip).is_private


def _devices() -> list:
    """The devices that the router knows on the home network."""
    global _cached_devices
    if _cached_devices is None:
        from openwrt_luci_rpc import OpenWrtRpc
        from openwrt_luci_rpc.exceptions import PageNotFoundError
        try:
            rpc = OpenWrtRpc(_host(), USERNAME, _load_password())
        except PageNotFoundError as exc:
            raise _Problem("ERR: The router answers, but it needs one more package for this: luci-mod-rpc. "
                           "Install it on the router under System > Software.") from exc
        # Linux calls a device "reachable" only for about half a minute after its last answer. Asking
        # for those alone would make every quiet device come and go.
        _cached_devices = [d for d in rpc.get_all_connected_devices(only_reachable=False) if _is_at_home(d)]
    return _cached_devices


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
        "manufacturer": "OpenWrt",
        "model":        "OpenWrt / LEDE",
    }


def get_status() -> dict:
    try:
        _check_deps()
        return {
            "wan_ip":            None,
            "uptime_sec":        None,
            "connected_clients": len(_devices()),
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
        # Names only for the devices that have a fixed address in the router's DHCP settings.
        return [{"ip": d.ip, "mac": d.mac, "hostname": d.hostname or "", "band": ""} for d in _devices()]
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
             "manufacturer": "OpenWrt", "model": "OpenWrt / LEDE"}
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
