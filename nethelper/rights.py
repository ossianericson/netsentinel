"""
Giving up rights, for good (Linux). Done before the first byte from anybody is read.

What is left is cap_net_raw: open a raw socket. Not root, no files of anybody, no way to get more.
"""
from __future__ import annotations

import ctypes
import os

NET_RAW = 13
NOBODY = 65534
_PR_SET_KEEPCAPS, _PR_CAPBSET_DROP, _PR_SET_NO_NEW_PRIVS = 8, 24, 38
_CAPABILITY_VERSION_3 = 0x20080522


class _Header(ctypes.Structure):
    _fields_ = [("version", ctypes.c_uint32), ("pid", ctypes.c_int)]


class _Data(ctypes.Structure):
    _fields_ = [("effective", ctypes.c_uint32), ("permitted", ctypes.c_uint32), ("inheritable", ctypes.c_uint32)]


def keep_only_net_raw(uid: int = NOBODY, gid: int = NOBODY) -> None:
    """Raises OSError when the right is not there, or a step fails: then nothing may go on."""
    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = [ctypes.c_int] + [ctypes.c_ulong] * 4

    def must(result: int, what: str) -> None:
        if result != 0:
            code = ctypes.get_errno()
            raise OSError(code, f"{what}: {os.strerror(code)}")

    if os.geteuid() == 0:                                            # type: ignore[attr-defined,unused-ignore]
        for capability in range(64):
            if capability != NET_RAW:
                libc.prctl(_PR_CAPBSET_DROP, capability, 0, 0, 0)    # fails beyond the last one, and in a snap for
                                                                     # all: "never get more" below closes that way too
        must(libc.prctl(_PR_SET_KEEPCAPS, 1, 0, 0, 0), "keep the right")
        os.setgroups([])                                             # type: ignore[attr-defined,unused-ignore]
        os.setresgid(gid, gid, gid)                                  # type: ignore[attr-defined,unused-ignore]
        os.setresuid(uid, uid, uid)                                  # type: ignore[attr-defined,unused-ignore]
    only = (_Data * 2)()
    only[0].effective = only[0].permitted = 1 << NET_RAW
    must(libc.capset(ctypes.byref(_Header(_CAPABILITY_VERSION_3, 0)), only), "give up the other rights")
    must(libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0), "never get more")
