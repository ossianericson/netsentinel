"""
NetSentinel Hardware Plugin — Synology Router (SRM)
Library: none — asks the router's own web interface (urllib only)
Tested:  against a simulated router (tests/_simulated_routers.py) that answers as SRM 1.3 does
         according to two public libraries: synology-srm and synology-srm-nodejs-api

Standalone test:
    python plugins/synology_plugin.py

Add it on the Hardware page, which asks for the router's address, your user name and your password.
Use the administrator's account: SRM gives these rights to no other.
The password goes over HTTPS (port 8001). Only when that port is closed: HTTP (port 8000).

Supports: RT6600ax, RT2600ac, MR2200ac, WRX560 running SRM.
Note: This is for Synology ROUTERS (SRM firmware), not NAS devices (DSM).
"""

import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

# ── Configuration ─────────────────────────────────────────────────────────────
HARDWARE_NAME    = "Synology Router"
HARDWARE_TYPE    = "router"
HARDWARE_IP      = "192.168.1.1"
HTTPS_PORT       = 8001
SRM_PORT         = 8000
USERNAME         = "admin"
DESCRIPTION      = "Synology SRM routers — RT6600ax, RT2600ac, MR2200ac, WRX560 (SRM firmware, not DSM NAS)"
CREDENTIAL_LABEL = "Password"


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


def _ask(base: str, page: str, sid: str = "", **question) -> dict:
    """One question to the router. It is posted: an address with the password in it ends up in logs."""
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE     # a router on the LAN makes its own certificate
    request = urllib.request.Request(f"{base}/webapi/{page}", data=urllib.parse.urlencode(question).encode(),
                                     headers={"Cookie": f"id={sid}"} if sid else {})
    with urllib.request.urlopen(request, timeout=10, context=context) as resp:
        answer = json.loads(resp.read())
    if answer.get("success"):
        return answer.get("data") or {}
    code = (answer.get("error") or {}).get("code")
    if code == 400:
        raise RuntimeError("login: no such account or wrong password")
    if code in (403, 404):
        raise _Problem("ERR: This account asks for a code from your phone (2-step verification), and the app "
                       "cannot enter one.")
    if code in (105, 117, 401, 402):
        raise _Problem(f'ERR: The router does not let user "{USERNAME}" see its devices. '
                       "Use the administrator's account.")
    raise _Problem(f"ERR: unexpected answer from {_host()} (error {code} for {question.get('api')})")


def _sign_in() -> tuple:
    """(address, session id)."""
    who = {"account": USERNAME, "passwd": _load_password()}
    login = {"api": "SYNO.API.Auth", "method": "Login", "version": 2, **who}
    secure = f"https://{_host()}:{HTTPS_PORT}"
    try:
        return secure, _ask(secure, "auth.cgi", **login)["sid"]
    except urllib.error.URLError as exc:
        if not isinstance(exc.reason, ConnectionRefusedError):
            raise
    plain = f"http://{_host()}:{SRM_PORT}"      # HTTPS is switched off on this router
    return plain, _ask(plain, "auth.cgi", **login)["sid"]


_cached_answers = None  # Per-poll cache — reset each exec_module call


def _fetch_all() -> tuple:
    """(internet address, devices at home): asked once per poll, in one session that is closed again."""
    global _cached_answers
    if _cached_answers is None:
        base, sid = _sign_in()
        try:
            devices = _ask(base, "entry.cgi", sid, api="SYNO.Core.Network.NSM.Device", method="get", version=1)
            try:
                wan = _ask(base, "entry.cgi", sid, api="SYNO.Core.Network.Router.ConnectionStatus", method="get",
                           version=1)
            except _Problem:
                wan = {}        # an older SRM without this question
        finally:
            try:
                _ask(base, "auth.cgi", sid, api="SYNO.API.Auth", method="Logout", version=2)
            except (OSError, ValueError, RuntimeError):
                pass  # the router ends the session by itself after a while
        _cached_answers = ((wan.get("ipv4") or {}).get("ip") or None,
                           [d for d in devices.get("devices", []) if d.get("is_online")])
    return _cached_answers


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
        "manufacturer": "Synology",
        "model":        "SRM Router",
    }


def get_status() -> dict:
    try:
        wan_ip, devices = _fetch_all()
        return {
            "wan_ip":            wan_ip,
            "uptime_sec":        None,
            "connected_clients": len(devices),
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
        return [
            {
                "ip":       d.get("ip_addr", ""),
                "mac":      d.get("mac", ""),
                "hostname": d.get("hostname", ""),
                "band":     d.get("band") or ("Wi-Fi" if d.get("is_wireless") else "Wired"),
            }
            for d in _fetch_all()[1]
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
             "manufacturer": "Synology", "model": "SRM Router"}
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
