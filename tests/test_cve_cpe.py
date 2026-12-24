"""Golden tests for modules/cve_cpe.py: which versions NVD's match criteria cover (trust week C2)."""
import pytest


def _m(criteria, vulnerable=True, **bounds):
    return {"criteria": criteria, "vulnerable": vulnerable, **bounds}


def _conf(*matches):
    return [{"nodes": [{"operator": "OR", "negate": False, "cpeMatch": list(matches)}]}]


_SSH = "cpe:2.3:a:openbsd:openssh:"
# As NVD publishes them: CVE-2023-38408 (fixed in 9.3p2) and CVE-2023-28531 (8.9 up to 9.3).
_CVE_38408 = _conf(_m(_SSH + "*:*:*:*:*:*:*:*", versionEndExcluding="9.3"),
                   _m(_SSH + "9.3:-:*:*:*:*:*:*"), _m(_SSH + "9.3:p1:*:*:*:*:*:*"))
_CVE_28531 = _conf(_m(_SSH + "*:*:*:*:*:*:*:*", versionStartIncluding="8.9", versionEndExcluding="9.3"))


@pytest.mark.parametrize("banner, conf, affected", [
    ("SSH-2.0-OpenSSH_8.9p1 Ubuntu-3ubuntu0.10", _CVE_38408, True),
    ("OpenSSH 9.3p1", _CVE_38408, True),
    ("OpenSSH 9.3p2", _CVE_38408, False),                 # the fixed release
    ("OpenSSH 9.6p1", _CVE_38408, False),
    ("OpenSSH 8.9p1", _CVE_28531, True),
    ("OpenSSH 8.8p1", _CVE_28531, False),                 # before the flaw came in
    ("OpenSSH 10.0p1", _CVE_28531, False),                # 10 > 9, not "1" < "9"
    ("nginx/1.18.0", _conf(_m("cpe:2.3:a:f5:nginx:*:*:*:*:*:*:*:*",
                              versionStartIncluding="0.6.18", versionEndExcluding="1.20.1")), True),
    ("nginx/1.20.1", _conf(_m("cpe:2.3:a:f5:nginx:*:*:*:*:*:*:*:*",
                              versionStartIncluding="0.6.18", versionEndExcluding="1.20.1")), False),
    ("dnsmasq-2.80", _conf(_m("cpe:2.3:a:thekelleys:dnsmasq:*:*:*:*:*:*:*:*",
                              versionEndIncluding="2.80")), True),
    # Another product, and a product that is only the platform:
    ("nginx/1.18.0", _conf(_m("cpe:2.3:a:f5:nginx_plus:*:*:*:*:*:*:*:*")), False),
    ("OpenSSH 8.9p1", _conf(_m(_SSH + "*:*:*:*:*:*:*:*", vulnerable=False)), False),
])
def test_a_version_is_matched_against_the_ranges_nvd_gives(banner, conf, affected):
    from modules.cve_cpe import identify, is_affected
    assert is_affected(conf, identify(banner)) is affected


@pytest.mark.parametrize("a, b, expected", [
    ("1.22", "1.22.0", 0), ("8.9", "8.10", -1), ("8.9", "8.9p1", -1), ("9.3p2", "9.3p1", 1),
    ("2.88rc3", "2.88", -1), ("1.3.5e", "1.3.5", 1), ("2020.81", "2019.78", 1),
])
def test_versions_compare_as_versions(a, b, expected):
    from modules.cve_cpe import compare_versions
    assert compare_versions(a, b) == expected


def test_a_product_keeps_its_patch_level_and_an_unknown_one_is_not_guessed():
    from modules.cve_cpe import identify
    ssh = identify("SSH-2.0-OpenSSH_9.3p2 Debian-1")
    assert (ssh.keyword, ssh.update, ssh.cpes) == ("OpenSSH 9.3", "p2", (("openbsd", "openssh"),))
    assert identify("FancyDaemon 3.1.4") is None and identify("Postfix") is None and identify("") is None


def test_an_old_entry_without_a_range_says_nothing_about_a_version_of_today():
    """CVE-2008-3844 (packages tampered with in 2008) names "every OpenSSH", with no range.
    Live, it was second in the list for OpenSSH 10.2. A new entry like it means "no fix yet"."""
    import time
    from modules.cve_cpe import identify, is_affected
    every = [{"nodes": [{"cpeMatch": [
        {"vulnerable": True, "criteria": "cpe:2.3:a:openbsd:openssh:*:*:*:*:*:*:*:*"}]}]}]
    openssh = identify("OpenSSH 10.2")
    assert not is_affected(every, openssh, "2008-08-27T20:41:00.000")
    assert is_affected(every, openssh, time.strftime("%Y-%m-%dT00:00:00.000"))
    assert is_affected(every, openssh)                          # no date: keep it
    every[0]["nodes"][0]["cpeMatch"][0]["versionEndExcluding"] = "10.3"
    assert is_affected(every, openssh, "2008-08-27T20:41:00.000")   # a range is still a range
