"""
NetSentinel Hardware Plugin — AVM FRITZ!Box
Library: fritzconnection  (pip install fritzconnection)
Tested:  with the real library against a simulated router (tests/_simulated_routers.py)
         fritzconnection 1.15

Standalone test:
    python plugins/fritzbox_plugin.py

Add it on the Hardware page, which asks for the box's address and your FRITZ!Box password.
No user name needed: the box names its last user itself. "Allow access for applications" must be on in
the box (Home Network > Network > Network Settings).
"""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

# ── Configuration ─────────────────────────────────────────────────────────────
HARDWARE_NAME      = "AVM FRITZ!Box"
HARDWARE_TYPE      = "router"
HARDWARE_IP        = "192.168.178.1"   # default FRITZ!Box LAN address
PYPI_PACKAGE       = "fritzconnection"
DESCRIPTION        = "AVM FRITZ!Box routers — all models"
CREDENTIAL_LABEL   = "Password"


def _check_deps():
    try:
        # Same `from ... import` spelling as in _get_fritz() (CodeQL py/import-and-import-from,
        # RULE-LINT5).
        from fritzconnection import FritzConnection  # noqa: F401
    except ImportError as exc:
        # Raise (never sys.exit) so get_status()/get_clients() catch this like any
        # other failure and classify it DEPS: via _fmt_err. PluginPollingWorker
        # treats a plugin's sys.exit() as a silent no-op poll (see its SystemExit
        # handler) — exiting here would report NO error at all to the user.
        raise ImportError("Missing dependency — run: pip install fritzconnection") from exc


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
        "manufacturer": "AVM",
        "model":        "FRITZ!Box",
    }


# ── Per-poll caches — reset each exec_module call ─────────────────────────────
_cached_fritz = None    # signing in reads some 40 descriptions from the box: once per poll
_cached_hosts = None    # one question per known device


def _get_fritz():
    global _cached_fritz
    if _cached_fritz is None:
        from fritzconnection import FritzConnection
        from fritzconnection.core import fritzconnection as core
        try:
            _cached_fritz = FritzConnection(address=_host(), password=_load_password(), timeout=10)
        except Exception as exc:
            if str(exc) == core.FRITZ_APPLICATION_ACCESS_DISABLED:
                raise _Problem(
                    "ERR: The FRITZ!Box answers, but it does not let apps in. In the FRITZ!Box open "
                    "Home Network > Network > Network Settings and switch on \"Allow access for applications\"."
                ) from exc
            raise
    return _cached_fritz


def _active_hosts() -> list:
    global _cached_hosts
    if _cached_hosts is None:
        from fritzconnection.lib.fritzhosts import FritzHosts
        _cached_hosts = FritzHosts(_get_fritz()).get_active_hosts()
    return _cached_hosts


def get_status() -> dict:
    try:
        _check_deps()
        from fritzconnection.lib.fritzstatus import FritzStatus
        fs = FritzStatus(_get_fritz())
        return {
            "wan_ip":            fs.external_ip,
            "uptime_sec":        fs.connection_uptime,
            "connected_clients": len(_active_hosts()),
            "extra":             {"is_connected": fs.is_connected},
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
        link = {"Ethernet": "Wired", "802.11": "Wi-Fi"}   # the box does not say which band
        return [
            {
                "ip":       h.get("ip",   "") or "",
                "mac":      h.get("mac",  "") or "",
                "hostname": h.get("name", "") or "",
                "band":     link.get(h.get("interface_type"), h.get("interface_type") or ""),
            }
            for h in _active_hosts()
        ]
    except Exception:
        return []  # get_clients() failures are non-fatal — return empty, not an error


# ── Standalone test ───────────────────────────────────────────────────────────
if __name__ == "__main__" and "--netsentinel" not in sys.argv:
    print("=== Info ===");    print(json.dumps(get_info(), indent=2))
    print("\n=== Status ==="); print(json.dumps(get_status(), indent=2, default=str))
    print("\n=== Clients ==="); print(json.dumps(get_clients(), indent=2))

# ── NetSentinel shim ──────────────────────────────────────────────────────────
if "--netsentinel" in sys.argv:
    import json as _json
    _info = {"name": HARDWARE_NAME, "type": HARDWARE_TYPE, "ip": HARDWARE_IP,
             "manufacturer": "AVM", "model": "FRITZ!Box"}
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
