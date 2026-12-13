"""A real, tiny MaxMind DB built byte by byte, for tests that must run the real maxminddb reader.

No writer library is a dependency. The file has one search-tree node whose two records both mean
"no data", so every lookup returns None; only the metadata (``database_type``) varies.
"""
from __future__ import annotations


def _mm_ctrl(t: int, size: int) -> bytes:
    return bytes([(t << 5) | size]) if t <= 7 else bytes([size, t - 7])


def _mm_str(s: str) -> bytes:
    b = s.encode()
    return _mm_ctrl(2, len(b)) + b


def _mm_uint(t: int, n: int, width: int) -> bytes:
    b = n.to_bytes(width, "big").lstrip(b"\0")
    return _mm_ctrl(t, len(b)) + b


def _mm_map(d: dict) -> bytes:
    return _mm_ctrl(7, len(d)) + b"".join(_mm_str(k) + v for k, v in d.items())


def mmdb_bytes(database_type: str) -> bytes:
    meta = _mm_map({
        "node_count": _mm_uint(6, 1, 4), "record_size": _mm_uint(5, 24, 2),
        "ip_version": _mm_uint(5, 4, 2), "database_type": _mm_str(database_type),
        "languages": _mm_ctrl(11, 1) + _mm_str("en"),
        "binary_format_major_version": _mm_uint(5, 2, 2),
        "binary_format_minor_version": _mm_uint(5, 0, 2),
        "build_epoch": _mm_uint(9, 1_700_000_000, 8),
        "description": _mm_map({"en": _mm_str("test")}),
    })
    # One search-tree node whose two records both mean "no data", then the data-section
    # separator and the metadata.
    return b"\x00\x00\x01\x00\x00\x01" + b"\x00" * 16 + b"\xab\xcd\xefMaxMind.com" + meta
