"""
NetSentinel Hardware Plugin — ASUS Router / ZenWiFi
Library: asusrouter  (pip install asusrouter)
Tested:  with the real library against a simulated router (tests/_simulated_routers.py)
         asusrouter 2.0 (async library, wrapped with asyncio.run)

Standalone test:
    python plugins/asus_plugin.py

Add it on the Hardware page, which asks for the router's address, your user name (the one you chose
when you set the router up; "admin" on older ones) and your password.

Supports: RT-AX88U, RT-AX86U, RT-AX58U, ZenWiFi AX (XT8), ZenWiFi Pro ET12, and all
          other routers running ASUSWRT or ASUSWRT-Merlin firmware.
"""

import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

# ── Configuration ─────────────────────────────────────────────────────────────
HARDWARE_NAME    = "ASUS Router"
HARDWARE_TYPE    = "router"
HARDWARE_IP      = "192.168.50.1"   # default ASUS LAN address
PYPI_PACKAGE     = "asusrouter"
USERNAME         = "admin"
DESCRIPTION      = "ASUS routers and ZenWiFi — ASUSWRT & Merlin firmware"
CREDENTIAL_LABEL = "Password"


def _check_deps():
    try:
        # Same `from ... import` spelling used in _fetch_clients_async() below --
        # a plain `import asusrouter` here would collide with that (CodeQL
        # py/import-and-import-from, RULE-LINT5).
        from asusrouter import AsusRouter  # noqa: F401
    except ImportError as exc:
        # Raise (never sys.exit) so get_status()/get_clients() catch this like any
        # other failure and classify it DEPS: via _fmt_err. PluginPollingWorker
        # treats a plugin's sys.exit() as a silent no-op poll (see its SystemExit
        # handler) — exiting here would report NO error at all to the user.
        raise ImportError("Missing dependency — run: pip install asusrouter") from exc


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


# ── Per-poll cache — reset each time exec_module creates a fresh namespace ────
_cached_clients = None  # shared by get_status and get_clients


async def _fetch_clients_async() -> list:
    """The devices that are online now."""
    from asusrouter import AsusRouter
    from asusrouter.modules.clients import ARClientsSourceUniversal
    router = AsusRouter(hostname=_host(), username=USERNAME, password=_load_password(), use_ssl=False)
    try:
        if not await router.async_connect():
            raise _Problem(f"NET: no answer from {_host()}")
        data = await router.async_fetch_data(ARClientsSourceUniversal, force=True) or {}
    finally:
        # ASUS lets one person in at a time: an app that stays signed in locks the owner out.
        await router.async_close()
    clients = data.get(ARClientsSourceUniversal) or {}
    return [c for c in clients.values() if c.online and c.connection]


def _fetch_clients() -> list:
    """Run the async fetch once per poll; get_clients() reuses what get_status() got."""
    global _cached_clients
    if _cached_clients is None:
        _cached_clients = asyncio.run(_fetch_clients_async())
    return _cached_clients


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


_NEVER = 10 ** 9    # seconds


def _reason(exc: BaseException) -> tuple:
    """(the router's own number for why it lets nobody in, for how many seconds), or (None, 0)."""
    cur: "BaseException | None" = exc
    while cur is not None:
        number = getattr(cur, "error", None)
        if isinstance(number, int) and number >= 0:     # below zero: a number the library does not know
            return int(number), getattr(cur, "timeout", None) or 0
        cur = cur.__cause__
    return None, 0


def _failure(exc: Exception) -> dict:
    """What went wrong, and for how many seconds to leave the router alone. After five wrong passwords it
    lets nobody in, its owner included, and ASUS points to a factory reset (its FAQ 1045119). So a
    refused one is never tried twice, and only a wrong password is called one."""
    number, seconds = _reason(exc)
    if number == 3:
        return {"error": f'AUTH: the router refused user "{USERNAME}" with this password', "try_again_after": _NEVER}
    if number == 7:
        seconds = seconds or 300
        return {"error": "ERR: After too many wrong passwords the router has locked its sign-in for "
                         f"{-(-seconds // 60)} minutes.", "try_again_after": seconds + 60}
    if number == 9:
        return {"error": "ERR: The router lets one person in at a time, and someone else is signed in."}
    if number == 10:
        return {"error": "ERR: After a wrong password the router asks for the characters in a picture. Sign in once "
                         f"on its own page (http://{_host()}), then try again here.", "try_again_after": _NEVER}
    if number == 11:
        return {"error": "ERR: After too many wrong passwords the router is locked, for everyone. ASUS' way out is "
                         "its reset button.", "try_again_after": _NEVER}
    error = _fmt_err(exc)
    if error.startswith("AUTH: the router refused"):    # it answered the sign-in, but did not judge the password
        what = f"error {number}" if number is not None else str(((exc.__cause__ or exc).args or ("",))[0])
        error = f"ERR: unexpected answer from {_host()} ({what})"
    return {"error": error}


def get_info() -> dict:
    return {
        "name":         HARDWARE_NAME,
        "type":         HARDWARE_TYPE,
        "ip":           _host(),
        "manufacturer": "ASUS",
        "model":        "Router / ZenWiFi",
    }


def get_status() -> dict:
    try:
        _check_deps()
        return {
            "wan_ip":            None,
            "connected_clients": len(_fetch_clients()),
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
        from asusrouter.modules.clients import active_link
        bands = {"2g1": "2.4G", "2g2": "2.4G", "5g1": "5G", "5g2": "5G-2", "6g1": "6G", "6g2": "6G-2",
                 "2g": "2.4G", "5g": "5G", "6g": "6G"}      # the last three: the router did not say which radio
        result = []
        for client in _fetch_clients():
            link = client.connection
            radio = active_link(link)       # Wi-Fi 7 devices can use several at once: the busiest one
            mac, name = str(client.mac), client.name or ""
            if link.type.value == "wired":
                band = "Wired"
            else:
                band = bands.get((radio.band or radio.frequency).value, "") if radio else ""
            result.append({
                "ip":       str(link.ip or ""),
                "mac":      mac,
                "hostname": "" if name == mac else name,   # a device without a name is named by its MAC
                "band":     band,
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
             "manufacturer": "ASUS", "model": "Router / ZenWiFi"}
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
