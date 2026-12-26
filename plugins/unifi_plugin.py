"""
NetSentinel Hardware Plugin — Ubiquiti UniFi
Library: pyunifi  (pip install pyunifi)
Tested:  with the real library against a simulated router (tests/_simulated_routers.py)
         pyunifi 2.21  /  UniFi OS (UDM, UDM Pro, UDM SE, Cloud Key Gen2+)

Standalone test:
    python plugins/unifi_plugin.py

Add it on the Hardware page, which asks for the console's address, your user name and your password.
Use a user of the console that is restricted to local access: a Ubiquiti account asks for a code from
your phone, and does not get in here.

For older non-UniFi-OS controllers change CONTROLLER_VERSION to "v5".
"""

import functools
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

# ── Configuration ─────────────────────────────────────────────────────────────
HARDWARE_NAME       = "Ubiquiti UniFi"
HARDWARE_TYPE       = "router"
HARDWARE_IP         = "192.168.1.1"
USERNAME            = "admin"
CONTROLLER_VERSION  = "UDMP-unifiOS"   # or "v5" for older standalone controllers
PYPI_PACKAGE        = "pyunifi"
DESCRIPTION         = "Ubiquiti UniFi — UDM, UDM Pro, Cloud Key Gen2+"
CREDENTIAL_LABEL    = "Password"


def _check_deps():
    try:
        import pyunifi  # noqa: F401
    except ImportError as exc:
        # Raise (never sys.exit) so get_status()/get_clients() catch this like any
        # other failure and classify it DEPS: via _fmt_err. PluginPollingWorker
        # treats a plugin's sys.exit() as a silent no-op poll (see its SystemExit
        # handler) — exiting here would report NO error at all to the user.
        raise ImportError("Missing dependency — run: pip install pyunifi") from exc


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
        "manufacturer": "Ubiquiti",
        "model":        "UniFi",
    }


_cached_ctrl = None  # Per-poll cache — reset each exec_module call


def _make_controller():
    global _cached_ctrl
    if _cached_ctrl is None:
        from pyunifi.controller import APIError, Controller

        class _Controller(Controller):
            """The library sets no time limit: a console that stops answering half-way would hold
            this check, and with it the page's last state, for good."""

            def __setattr__(self, name, value):
                if name == "session":
                    value.request = functools.partial(value.request, timeout=15)
                super().__setattr__(name, value)

        try:
            _cached_ctrl = _Controller(
                _host(), USERNAME, _load_password(),
                version=CONTROLLER_VERSION,
                ssl_verify=False,
            )
        except APIError as exc:     # "Login failed - status code: …", whatever the reason
            if "499" in str(exc):
                raise _Problem("ERR: This account asks for a code from your phone, and the app cannot enter one. "
                               "Create a user on the console that is restricted to local access, and use that "
                               "one here.") from exc
            if not any(code in str(exc) for code in ("400", "401", "403")):
                raise _Problem(f"ERR: unexpected answer from {_host()} ({exc})") from exc
            raise
    return _cached_ctrl


def get_status() -> dict:
    try:
        _check_deps()
        c = _make_controller()
        sites = c.get_sites()
        n_clients = len(c.get_clients())
        return {
            "wan_ip":            None,
            "connected_clients": n_clients,
            "extra": {
                "sites": [s.get("desc", s.get("name", "")) for s in sites],
            },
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
        c = _make_controller()
        _BAND = {"ng": "2.4G", "na": "5G", "6e": "6G"}
        return [
            {
                "ip":       cl.get("ip", ""),
                "mac":      cl.get("mac", ""),
                "hostname": cl.get("hostname", "") or cl.get("name", ""),
                "band":     "Wired" if cl.get("is_wired") else _BAND.get(cl.get("radio", ""), cl.get("radio", "")),
                "unit":     cl.get("ap_mac", ""),
            }
            for cl in c.get_clients()
        ]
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
             "manufacturer": "Ubiquiti", "model": "UniFi"}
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
