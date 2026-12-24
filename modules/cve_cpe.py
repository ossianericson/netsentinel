"""
cve_cpe — does a CVE's list of affected software cover this product and version?

NVD describes affected software as CPE match criteria: an exact version, or a range
("8.9 up to, not including, 9.3"). A keyword search only finds the CVEs whose *text*
names the version, so it misses every range. This module names the product the way NVD
does and evaluates the criteria here, on this PC, so the outcome does not depend on how
the NVD server interprets a version.

A distribution may have fixed a flaw without changing the version it shows, so a match
is a *possible* CVE, never a confirmed one.

Pure Python, no network, no PyQt.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import List, Optional, Tuple

# banner pattern → name shown and searched for, NVD (vendor, product) names.
# Groups: 1 = version, 2 (optional) = patch level or letter ("p1" in 8.9p1, "e" in 1.3.5e).
# Order matters: the first match wins. A name that finds nothing at all in NVD is treated
# as a wrong name by cve_lookup (it falls back to the keyword), never as "no CVEs".
_V = r"(\d+(?:\.\d+)*)"
_PRODUCTS: List[Tuple[str, str, Tuple[Tuple[str, str], ...]]] = [
    (rf"OpenSSH[_ /-]?{_V}(p\d+)?",     "OpenSSH",          (("openbsd", "openssh"),)),
    (rf"dropbear[_ ]?{_V}",             "Dropbear SSH",     (("dropbear_ssh_project", "dropbear_ssh"),)),
    (rf"dnsmasq[-/ ]{_V}",              "dnsmasq",          (("thekelleys", "dnsmasq"),)),
    (rf"Tomcat/{_V}",                   "Apache Tomcat",    (("apache", "tomcat"),)),
    (rf"Apache/{_V}",                   "Apache httpd",     (("apache", "http_server"),)),
    (rf"Microsoft-IIS/{_V}",            "Microsoft IIS",    (("microsoft", "internet_information_services"),
                                                             ("microsoft", "internet_information_server"))),
    (rf"nginx/{_V}",                    "nginx",            (("f5", "nginx"), ("f5", "nginx_open_source"))),
    (rf"vsftpd {_V}",                   "vsftpd",           (("vsftpd_project", "vsftpd"),)),
    (rf"ProFTPD {_V}([a-z])?\b",        "ProFTPD",          (("proftpd", "proftpd"),)),
    (rf"Exim {_V}",                     "Exim",             (("exim", "exim"),)),
    (rf"Postfix[ /]{_V}",               "Postfix",          (("postfix", "postfix"),)),
    (rf"Dovecot[ /]{_V}",               "Dovecot",          (("dovecot", "dovecot"),)),
    (rf"OpenVPN {_V}",                  "OpenVPN",          (("openvpn", "openvpn"),)),
    (rf"MySQL\s+{_V}",                  "MySQL",            (("oracle", "mysql"), ("mysql", "mysql"))),
    (rf"MariaDB\s+{_V}",                "MariaDB",          (("mariadb", "mariadb"),)),
    (rf"PostgreSQL\s+{_V}",             "PostgreSQL",       (("postgresql", "postgresql"),)),
    (rf"redis\s+{_V}",                  "Redis",            (("redis", "redis"), ("redislabs", "redis"))),
    (rf"Samba\s+{_V}",                  "Samba",            (("samba", "samba"),)),
    (rf"lighttpd/{_V}",                 "lighttpd",         (("lighttpd", "lighttpd"),)),
    (rf"IceWarp\s+{_V}",                "IceWarp",          ()),   # keyword only
]

# Older than the release it precedes: 2.88rc3 < 2.88.
_PRE_RELEASE = ("rc", "beta", "alpha", "pre", "dev", "test")


@dataclass(frozen=True)
class Software:
    """A product and version recognised in a banner."""
    name:    str
    version: str
    update:  str = ""                                   # "p1", "e", or "" when not shown
    cpes:    Tuple[Tuple[str, str], ...] = ()           # NVD (vendor, product) names

    @property
    def keyword(self) -> str:
        return f"{self.name} {self.version}"


def identify(banner: str) -> Optional[Software]:
    """The product and version a banner names, or None when it is not a known product."""
    for pattern, name, cpes in _PRODUCTS:
        m = re.search(pattern, banner or "", re.IGNORECASE)
        if m:
            update = (m.group(2) or "").lower() if m.lastindex and m.lastindex > 1 else ""
            return Software(name, m.group(1), update, cpes)
    return None


def match_string(vendor: str, product: str) -> str:
    """The CPE match string for every version of a product."""
    return f"cpe:2.3:a:{vendor}:{product}:*:*:*:*:*:*:*:*"


# ── Versions ──────────────────────────────────────────────────────────────────

def _parts(version: str) -> list:
    out = []
    for tok in re.findall(r"\d+|[a-z]+", version.lower()):
        if tok.isdigit():
            out.append((1, int(tok), ""))
        else:
            out.append((0 if tok in _PRE_RELEASE else 1, 0, tok))
    return out


def compare_versions(a: str, b: str) -> int:
    """-1, 0 or 1. 1.22 equals 1.22.0; 8.9 < 8.9p1 < 8.10; 2.88rc3 < 2.88."""
    pa, pb = _parts(a), _parts(b)
    width = max(len(pa), len(pb))
    pad = (1, 0, "")
    pa += [pad] * (width - len(pa))
    pb += [pad] * (width - len(pb))
    return (pa > pb) - (pa < pb)


# ── Match criteria ────────────────────────────────────────────────────────────

_BOUNDS = ("versionStartIncluding", "versionStartExcluding",
           "versionEndIncluding", "versionEndExcluding")
# An entry for "every version", without a range, says "not fixed yet" when it is new. Years
# later it says nothing about today's version: CVE-2008-3844 matched OpenSSH of 2026.
_NO_RANGE_MAX_AGE_S = 3 * 365 * 86400


def _is_old(published: str) -> bool:
    """True when an NVD publication date is too old for an entry without a range."""
    limit = time.strftime("%Y-%m-%d", time.gmtime(time.time() - _NO_RANGE_MAX_AGE_S))
    return bool(published) and published[:10] < limit


def _covers(match: dict, sw: Software, old: bool = False) -> bool:
    """True when one NVD cpeMatch entry says this product and version is vulnerable.
    `old` = the CVE is years old, so an entry without a version range does not count."""
    if not match.get("vulnerable"):
        return False                       # only the platform it runs on
    fields = [re.sub(r"\\(.)", r"\1", f)
              for f in re.split(r"(?<!\\):", str(match.get("criteria", "")))]
    if len(fields) < 7 or (fields[3], fields[4]) not in sw.cpes:
        return False
    version, update = fields[5], fields[6]
    if version == "-":
        return False                       # NVD names no version

    if version != "*":
        if compare_versions(version, sw.version) != 0:
            return False
        if update == "*" or not sw.update:
            return True
        return update.lower() == sw.update
    if old and not any(match.get(key) for key in _BOUNDS):
        return False

    def against(bound: str) -> int:
        """This version compared with a bound, at the precision the bound has."""
        exact = bool(re.search(r"[a-z]", bound.lower()))
        return compare_versions(sw.version + sw.update if exact else sw.version, bound)

    for key, outside in (
        ("versionStartIncluding", lambda c: c < 0),
        ("versionStartExcluding", lambda c: c <= 0),
        ("versionEndIncluding",   lambda c: c > 0),
        ("versionEndExcluding",   lambda c: c >= 0),
    ):
        bound = match.get(key)
        if bound and outside(against(str(bound))):
            return False
    return True


def is_affected(configurations: list, sw: Software, published: str = "") -> bool:
    """True when a CVE's `configurations` (NVD CVE API 2.0) cover this software.
    `published` is its publication date (ISO), "" when not known."""
    old = _is_old(published)
    return any(
        _covers(match, sw, old)
        for config in configurations or []
        for node in config.get("nodes", [])
        if not node.get("negate")
        for match in node.get("cpeMatch", [])
    )
