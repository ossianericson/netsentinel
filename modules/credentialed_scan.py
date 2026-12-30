"""
Credentialed Deep Scan — public entry point.

Dataclasses, SSH backends, and output parsers live in
modules/credentialed_scan_helpers.py (S20-2 sprint split).

─── CREDENTIAL HANDLING ────────────────────────────────────────────────────────

  1. In-memory only.
     SSH password and private-key path are accepted as function arguments and
     held only in local variables for the duration of the SSH session.
     They are never assigned to any attribute of CredScanResult or any other
     persistent object, and are never written to disk in any form.

  2. Not included in any report output.
     CredScanResult — the only object passed to report_exporter — contains no
     password, key material, or authentication token fields.

  3. No outbound connections outside the target host.

Authentication options:
  - SSH: password or private-key file
  - Windows: username + password (invokes PowerShell via SSH — no pywinrm needed)
"""

from __future__ import annotations

import threading
from typing import List, Optional

from modules.app_paths import OUTSIDE_THE_SNAP, snap
from modules.credentialed_scan_helpers import (
    PARAMIKO_AVAILABLE, ProgressCB,
    SoftwareEntry, ServiceEntry, UserEntry, PatchInfo,
    ListeningPort, CredScanResult, SSHUnreachableError,
    _run_ssh_paramiko, _run_ssh_subprocess,
    _LINUX_CMDS, _WINDOWS_CMDS,
    _parse_linux, _parse_windows,
)

# Re-export all public names so existing callers continue to work.
__all__ = [
    "PARAMIKO_AVAILABLE", "ProgressCB",
    "SoftwareEntry", "ServiceEntry", "UserEntry", "PatchInfo",
    "ListeningPort", "CredScanResult",
    "credentialed_ssh_scan",
]


# ── Public API ────────────────────────────────────────────────────────────────

def _unreachable_reason(host: str, ssh_port: int, exc: Exception) -> str:
    return (
        f"Could not establish an SSH connection to {host}:{ssh_port} — {exc}. "
        "The host may be offline, blocking this port, or unreachable from this "
        "network, so this scan cannot confirm any login credentials for it."
    )


def credentialed_ssh_scan(
    host: str,
    *,
    ssh_port: int = 22,
    username: str = "root",
    password: Optional[str] = None,
    key_path: Optional[str] = None,
    os_hint: str = "auto",
    timeout: float = 15.0,
    progress_cb: ProgressCB = None,
    stop_event: Optional[threading.Event] = None,
) -> CredScanResult:
    """
    Main entry point.  Connects via SSH and returns a CredScanResult.

    os_hint: "linux" | "windows" | "macos" | "auto" (detect from uname)
    """
    import shutil
    stop = stop_event or threading.Event()
    result = CredScanResult(host=host)

    if snap() is not None:
        result.error = f"A snap may not use SSH or your keys. {OUTSIDE_THE_SNAP}"
        return result
    if not PARAMIKO_AVAILABLE and not shutil.which("ssh"):
        result.error = (
            "Neither paramiko nor the system ssh binary is available. "
            "Install paramiko (pip install paramiko) or ensure openssh-client is installed."
        )
        return result

    def _run(commands: List[str]) -> dict[str, str]:
        backend = _run_ssh_paramiko if PARAMIKO_AVAILABLE else _run_ssh_subprocess
        return backend(host, ssh_port, username, password, key_path,
                       commands, timeout, progress_cb, stop)

    # Detect OS. "cmd /c ver" answers "Microsoft Windows [Version …]" in every language; a
    # Windows shell answers uname with a translated "not recognized", so it read as Linux.
    try:
        uname_out = _run(["uname -s"]).get("uname -s", "").strip().lower()
        if os_hint == "auto" and "linux" not in uname_out and "darwin" not in uname_out:
            uname_out = _run(["cmd /c ver"]).get("cmd /c ver", "").lower()
    except SSHUnreachableError as exc:
        result.not_testable = True
        result.not_testable_reason = _unreachable_reason(host, ssh_port, exc)
        return result
    except Exception as exc:
        result.error = str(exc)
        return result

    if os_hint == "auto":
        if "linux" in uname_out:
            os_hint = "linux"
        elif "darwin" in uname_out:
            os_hint = "macos"
        elif "windows" in uname_out:
            os_hint = "windows"
        else:
            os_hint = "linux"   # best guess

    result.os_type = os_hint

    # Run full command set
    cmds = _WINDOWS_CMDS if os_hint == "windows" else _LINUX_CMDS
    if progress_cb:
        progress_cb(f"OS detected: {os_hint} — running {len(cmds)} commands…")

    try:
        outputs = _run(cmds)
    except SSHUnreachableError as exc:
        result.not_testable = True
        result.not_testable_reason = _unreachable_reason(host, ssh_port, exc)
        return result
    except Exception as exc:
        result.error = str(exc)
        return result

    # Parse
    if os_hint == "windows":
        parsed = _parse_windows(outputs)
    else:
        parsed = _parse_linux(outputs)

    # Merge parsed into result (keep host)
    result.software = parsed.software
    result.services = parsed.services
    result.users = parsed.users
    result.patch_info = parsed.patch_info
    result.listening_ports = parsed.listening_ports
    result.failed_logins = parsed.failed_logins
    result.sudo_nopasswd_entries = parsed.sudo_nopasswd_entries
    result.raw_notes = parsed.raw_notes
    result.serial_number = parsed.serial_number
    result.active_sessions = parsed.active_sessions

    if progress_cb:
        progress_cb(f"Done — {result.plain_verdict}")
    return result
