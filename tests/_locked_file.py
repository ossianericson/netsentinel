"""A file as Excel holds it: everybody may read it, nobody may write to it. Real on Windows, played elsewhere."""
from __future__ import annotations

import builtins
import contextlib
import errno
import sys
from pathlib import Path


@contextlib.contextmanager
def open_in_excel(path):
    path = Path(path)
    if sys.platform == "win32":
        import ctypes.wintypes
        word, text = ctypes.wintypes.DWORD, ctypes.wintypes.LPCWSTR
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.restype = ctypes.c_void_p
        k32.CreateFileW.argtypes = [text, word, word, ctypes.c_void_p, word, word, ctypes.c_void_p]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        read_write, others_read, existing = 0x80000000 | 0x40000000, 1, 3
        handle = None
        for _ in range(200):        # the logger may have it open for the length of one row
            handle = k32.CreateFileW(str(path), read_write, others_read, None, existing, 0, None)
            if handle != ctypes.c_void_p(-1).value:
                break
        assert handle not in (None, ctypes.c_void_p(-1).value), ctypes.get_last_error()
        try:
            yield
        finally:
            k32.CloseHandle(handle)
        return
    real = builtins.open

    def refusing(file, mode="r", *args, **kwargs):
        if set(mode) & set("wax+") and not isinstance(file, int) and Path(file) == path:
            raise PermissionError(13, "Permission denied", str(file))
        return real(file, mode, *args, **kwargs)
    builtins.open = refusing
    try:
        yield
    finally:
        builtins.open = real


@contextlib.contextmanager
def full_disk(folder):
    """Nothing can be written below *folder* any more."""
    folder, real = Path(folder), builtins.open

    def refusing(file, mode="r", *args, **kwargs):
        if set(mode) & set("wax+") and not isinstance(file, int) and folder in Path(file).parents:
            raise OSError(errno.ENOSPC, "No space left on device", str(file))
        return real(file, mode, *args, **kwargs)
    builtins.open = refusing
    try:
        yield
    finally:
        builtins.open = real
