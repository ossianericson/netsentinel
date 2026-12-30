"""
The helper as a program of its own (Linux). NetSentinel starts it, in one of two ways:

    --stdio     as a child of pkexec: whoever typed an administrator's password talks to it over its
                own stdin and stdout, which nobody else can reach
    --socket    by systemd, on the first connection to its socket: each caller is checked, and it ends
                when nobody has asked for a minute
"""
from __future__ import annotations

import errno
import json
import os
import socket
import struct
import sys
import threading
from typing import Callable, Dict, NamedTuple, Set, Tuple

from nethelper import rights
from nethelper.session import Session

try:
    import grp
    import pwd
except ImportError:          # Windows: this file is only read there, never run
    grp = pwd = None         # type: ignore[assignment]

#: Whose members are administrators, on the systems there are, and a group for everybody else who should.
GROUPS = ("sudo", "admin", "wheel", "netsentinel")
MOST_CALLS = 4               # conversations for one account
IDLE_S = 60.0

_SO_PEERCRED, _SO_PEERSEC, _SO_PEERGROUPS = 17, 31, 59
_FIRST_SOCKET = 3            # where systemd puts it


class Caller(NamedTuple):
    pid: int
    uid: int
    groups: Set[int]
    label: str               # what AppArmor knows the program as, "" where there is none


def caller_of(connection: socket.socket) -> Caller:
    """Who is at the other end. The kernel says so, not the caller."""
    pid, uid, gid = struct.unpack("3i", connection.getsockopt(socket.SOL_SOCKET, _SO_PEERCRED, 12))
    groups = {gid}
    try:
        raw = connection.getsockopt(socket.SOL_SOCKET, _SO_PEERGROUPS, 1024)
        groups |= set(struct.unpack(f"{len(raw) // 4}I", raw))
    except OSError:
        pass  # a member of more than 256 groups, or an old kernel: the main group still counts
    try:
        label = connection.getsockopt(socket.SOL_SOCKET, _SO_PEERSEC, 1024).rstrip(b"\0").decode("utf-8", "replace")
    except OSError:
        label = ""
    return Caller(pid, uid, groups, label)


def may_ask(caller: Caller) -> bool:
    """Root and administrators. From inside a snap, only the snap's own programs."""
    snap = os.environ.get("SNAP_INSTANCE_NAME", "")
    if snap and caller.label and not caller.label.startswith(f"snap.{snap}."):
        return False
    trusted = set()
    for name in GROUPS:
        try:
            trusted.add(grp.getgrnam(name).gr_gid)          # type: ignore[attr-defined,unused-ignore]
        except KeyError:
            continue
    return caller.uid == 0 or bool(caller.groups & trusted)


def _refuse(connection: socket.socket, code: str) -> None:
    try:
        connection.sendall(json.dumps({"ev": "error", "id": None, "code": code, "detail": ""}).encode() + b"\n")
    except OSError:
        pass  # gone already
    connection.close()


def serve(listener: socket.socket, log: Callable[[str], None], idle_s: float = IDLE_S) -> None:
    """Take calls until nobody has asked for idle_s."""
    listener.settimeout(idle_s)
    talking: Dict[int, int] = {}
    lock = threading.Lock()
    written = ""

    def write(what: str, who: Caller) -> None:
        nonlocal written
        line = f"{what}: pid {who.pid}, account {who.uid} {who.label}".rstrip()
        if line != written:              # a window that may not ask tries again every few seconds
            log(line)
        written = line

    def talk(connection: socket.socket, uid: int) -> None:
        try:
            with connection:
                Session(connection.fileno(), connection.fileno()).run()
        finally:
            with lock:
                talking[uid] -= 1

    while True:
        try:
            connection, _ = listener.accept()
        except TimeoutError:
            with lock:
                if not any(talking.values()):
                    return
            continue
        caller = caller_of(connection)
        if not may_ask(caller):
            write("refused", caller)
            _refuse(connection, "not_allowed")
            continue
        with lock:
            full = talking.get(caller.uid, 0) >= MOST_CALLS
            if not full:
                talking[caller.uid] = talking.get(caller.uid, 0) + 1
        if full:
            _refuse(connection, "busy")
            continue
        write("connected", caller)
        connection.setblocking(True)
        threading.Thread(target=talk, args=(connection, caller.uid), daemon=True).start()


def _account() -> Tuple[int, int]:
    """Whom to become. The filter of a snap allows one account besides root: the one that snapd makes for services."""
    if "SNAP_INSTANCE_NAME" not in os.environ:
        return rights.NOBODY, rights.NOBODY
    account = pwd.getpwnam("_daemon_")                       # type: ignore[attr-defined,unused-ignore]
    return account.pw_uid, account.pw_gid


def _refuse_who_waits(listener: socket.socket) -> None:
    """Without this systemd would start the service again, for the same call."""
    listener.settimeout(0)
    try:
        while True:
            _refuse(listener.accept()[0], "no_permission")
    except OSError:
        pass  # nobody else


def main(argv: list) -> int:
    if argv not in (["--stdio"], ["--socket"]):
        print("This is the part of NetSentinel that may listen to the network. NetSentinel starts it by itself.",
              file=sys.stderr)
        return 2
    by_socket = argv == ["--socket"]
    listener = socket.socket(fileno=_FIRST_SOCKET) if by_socket and os.environ.get("LISTEN_FDS") == "1" else None
    try:
        rights.keep_only_net_raw(*_account())
    except (OSError, KeyError) as exc:
        print(json.dumps({"ev": "error", "id": None, "code": "no_permission", "detail": str(exc)}), flush=True)
        if listener is None:
            return 1
        _refuse_who_waits(listener)
        return 0
    if not by_socket:
        Session(0, 1).run()
        return 0
    if listener is None:
        print(f"systemd has to hand over one socket ({errno.errorcode[errno.EBADF]})", file=sys.stderr)
        return 2
    serve(listener, lambda text: print(text, flush=True))
    return 0
