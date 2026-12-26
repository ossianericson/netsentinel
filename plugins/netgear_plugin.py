"""
NetSentinel Hardware Plugin — Netgear Router / Orbi
Library: pynetgear  (pip install pynetgear)
Tested:  with the real library against a simulated router (tests/_simulated_routers.py)
         pynetgear 0.10

Standalone test:
    python plugins/netgear_plugin.py

Add it on the Hardware page, which asks for the router's address and your password. No user name
needed: on a Netgear router it is always "admin".

Supports: Orbi RBK863S/752, Nighthawk AX12/RAX200, R7000, R8000, R9000, and most
          Netgear routers with the SOAP management API enabled.
"""

import json
import os
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

# ── Configuration ─────────────────────────────────────────────────────────────
HARDWARE_NAME    = "Netgear Router"
HARDWARE_TYPE    = "router"
HARDWARE_IP      = "192.168.1.1"
PYPI_PACKAGE     = "pynetgear"
DESCRIPTION      = "Netgear routers and Orbi mesh — Nighthawk, Orbi RBK series"
CREDENTIAL_LABEL = "Password"


def _check_deps():
    try:
        # Same `from ... import` spelling used later for the real client --
        # a plain `import pynetgear` here would collide with that (CodeQL
        # py/import-and-import-from, RULE-LINT5).
        from pynetgear import Netgear  # noqa: F401
    except ImportError as exc:
        # Raise (never sys.exit) so get_status()/get_clients() catch this like any
        # other failure and classify it DEPS: via _fmt_err. PluginPollingWorker
        # treats a plugin's sys.exit() as a silent no-op poll (see its SystemExit
        # handler) — exiting here would report NO error at all to the user.
        raise ImportError("Missing dependency — run: pip install pynetgear") from exc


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
        "manufacturer": "Netgear",
        "model":        "Router / Orbi",
    }


_cached_ng = None       # Per-poll caches — reset each exec_module call
_cached_devices = None


def _answers(port: int) -> bool:
    try:
        socket.create_connection((_host(), port), timeout=3).close()
    except OSError:
        return False
    return True


def _why_not(answers: list) -> str:
    """Why the sign-in failed. "503" is a router that is still starting, not a wrong password."""
    got = [r for r in answers if r is not None]
    if any(r.status_code == 401 or "<ResponseCode>401<" in r.text for r in got):
        return "AUTH: the router refused this password"
    status = ", ".join(sorted({str(r.status_code) for r in got})) or "nothing"
    return f"ERR: unexpected answer from {_host()} (sign-in: {status})"


def _make_client():
    """A client that is signed in. The library answers every failure with None and a line in the
    log, so what went wrong is worked out here."""
    global _cached_ng
    if _cached_ng is None:
        from pynetgear import Netgear, const
        password, anyone, answers = _load_password(), False, []

        class _Client(Netgear):
            """Keeps what the router answered."""

            def _make_request(self, *args, **kwargs):
                success, response = super()._make_request(*args, **kwargs)
                answers.append(response)
                return success, response
        # Port 5000 on most models, 5555, 443 or 80 on newer ones and on Orbi.
        for port, ssl in dict.fromkeys([(const.DEFAULT_PORT, False), *const.ALL_PORTS]):
            if not _answers(port):
                continue
            anyone = True
            client = _Client(password=password, host=_host(), port=port, ssl=ssl)
            if client.login():
                _cached_ng = client
                break
        else:
            raise _Problem(_why_not(answers) if anyone else f"NET: no answer from {_host()}")
    return _cached_ng


def _attached_devices() -> list:
    global _cached_devices
    if _cached_devices is None:
        client = _make_client()
        found = client.get_attached_devices_2()     # with the band; older models have only the short list
        if found is None:
            found = client.get_attached_devices()
        if found is None:
            raise _Problem("ERR: The router did not send its list of devices. It is asked again at the next check.")
        _cached_devices = found
    return _cached_devices


def get_status() -> dict:
    try:
        _check_deps()
        ng = _make_client()
        info = ng.get_info() or {}
        return {
            "wan_ip":            (ng.get_wan_ip_con_info() or {}).get("NewExternalIPAddress"),
            "uptime_sec":        None,
            "connected_clients": len(_attached_devices()),
            "extra": {
                "firmware": info.get("Firmwareversion", ""),
                "model":    info.get("ModelName", ""),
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
        band = {"wired": "Wired", "wireless": "Wi-Fi", "2.4ghz": "2.4G", "5ghz": "5G", "6ghz": "6G"}
        return [
            {
                "ip":       d.ip or "",
                "mac":      d.mac or "",
                "hostname": d.name or "",
                "band":     band.get((d.type or "").lower(), d.type or ""),
            }
            for d in _attached_devices()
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
             "manufacturer": "Netgear", "model": "Router / Orbi"}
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
