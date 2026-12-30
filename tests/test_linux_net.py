"""modules/linux_net.py: addresses, router and neighbours of a Linux PC, as modules/utils_net.py passes them on."""
from __future__ import annotations

import sys
from datetime import datetime

import pytest

from modules import linux_net, utils_net
from nethelper import netlink


@pytest.fixture
def no_commands(monkeypatch):
    """A small Linux, or a snap: neither ip nor arp, and /proc/net/arp is closed."""
    def missing(cmd, **_k):
        raise FileNotFoundError(2, "No such file or directory", cmd[0])
    monkeypatch.setattr(utils_net.platform, "system", lambda: "Linux")
    monkeypatch.setattr(linux_net.subprocess, "check_output", missing)
    monkeypatch.setattr(linux_net, "_arp_table", lambda: missing(["arp"]))


def _kernel_says(monkeypatch, addresses=(), way=None, neighbours=None):
    monkeypatch.setattr(netlink, "links", lambda: {
        1: netlink.Link("lo", "", True, False), 2: netlink.Link("enp3s0", "02:00:00:00:00:10", True, True)})
    monkeypatch.setattr(netlink, "addresses", lambda: [netlink.Address(*a) for a in addresses])
    monkeypatch.setattr(netlink, "default_route", lambda: way and netlink.Route(*way))
    monkeypatch.setattr(netlink, "neighbours", lambda answered=False: neighbours or {})


def test_linux_needs_no_command_to_know_its_network(monkeypatch, tmp_path, no_commands):
    """A snap has neither ip nor arp: no address, no router, and so no device was found."""
    _kernel_says(monkeypatch, [(1, "127.0.0.1", 8), (2, "192.168.1.9", 24), (2, "169.254.7.7", 16)], ("192.168.1.1", 2),
                 {"192.168.1.1": "aa:bb:cc:dd:ee:ff", "192.168.1.255": "ff:ff:ff:ff:ff:ff", "224.0.0.251": "01:00:5e:00:00:fb"})
    info = utils_net.get_network_info()
    assert info["local_ips"] == [{"ip": "192.168.1.9", "mask": "24", "adapter": "enp3s0"}]
    assert (info["gateway"], info["gateway_mac"]) == ("192.168.1.1", "aa:bb:cc:dd:ee:ff")
    assert utils_net.get_arp_snapshot() == {"192.168.1.1": "aa:bb:cc:dd:ee:ff"}
    monkeypatch.setattr(utils_net, "Path", lambda _where: tmp_path)
    for name, state in (("enp3s0", "unknown"), ("wlp2s0", "down"), ("lo", "unknown")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "operstate").write_text(state)
    assert sorted((a["name"], a["ipv4"], a["connected"]) for a in utils_net.get_interface_details()) == [
        ("enp3s0", "192.168.1.9", True), ("wlp2s0", "", False)]


@pytest.mark.parametrize("system, behind, expected", [
    ("nameserver 127.0.0.53\noptions edns0 trust-ad\nsearch lan\n", "nameserver 192.168.1.1\nnameserver 9.9.9.9\n", ["192.168.1.1", "9.9.9.9"]),
    ("nameserver 127.0.0.53\n", None, ["127.0.0.53"]),                            # a snap may not read the other file
    ("nameserver 127.0.0.53\n", "# no server known yet\n", ["127.0.0.53"]),
    ("nameserver 192.168.1.1\n", "nameserver 9.9.9.9\n", ["192.168.1.1"]),        # Debian: nothing stands between
    ("nameserver 127.0.0.1\n", "nameserver 9.9.9.9\n", ["127.0.0.1"]),            # a DNS server of one's own on this PC
    ("nameserver\n#nameserver 1.1.1.1\n", None, []), (None, None, [])])
def test_the_dns_servers_are_those_that_really_answer(monkeypatch, tmp_path, no_commands, system, behind, expected):
    """A stock Ubuntu asks a service of its own, which passes the question on and remembers the answer. The app showed
    that one, measured its memory, and so found every DNS server fast."""
    _kernel_says(monkeypatch)
    places = tmp_path / "etc", tmp_path / "run"
    for place, text in zip(places, (system, behind)):
        if text is not None:
            place.write_text(text)
    monkeypatch.setattr(linux_net, "_RESOLV_CONF", tuple(map(str, places)))
    assert utils_net.get_network_info()["dns_servers"] == expected


def test_a_snap_knows_its_adapters_though_their_files_are_closed(monkeypatch, tmp_path, no_commands):
    """Network Info showed no address and no speed there, and a cable without an address as unplugged."""
    from types import SimpleNamespace as Facts
    _kernel_says(monkeypatch, [(2, "192.168.1.9", 24)], ("192.168.1.1", 2))
    monkeypatch.setattr(netlink, "links", lambda: {
        2: netlink.Link("enp3s0", "02:00:00:00:00:10", True, True), 3: netlink.Link("enp4s0", "02:00:00:00:00:11", True, True)})
    monkeypatch.setattr(utils_net, "Path", lambda _where: tmp_path)
    monkeypatch.setattr(linux_net.psutil, "net_if_stats", lambda: {
        "enp3s0": Facts(isup=True, speed=1000), "enp4s0": Facts(isup=True, speed=0), "enp5s0": Facts(isup=False, speed=65535)})
    for name in ("enp3s0", "enp4s0", "enp5s0"):
        (tmp_path / name).mkdir()
    assert sorted((a["name"], a["mac"], a["speed_mbps"], a["connected"]) for a in utils_net.get_interface_details()) == [
        ("enp3s0", "02:00:00:00:00:10", 1000, True), ("enp4s0", "02:00:00:00:00:11", 0, True), ("enp5s0", "", 0, False)]


def test_the_lease_of_this_pc_is_known_without_networkmanager(monkeypatch, no_commands):
    """A snap may not ask NetworkManager, and a server often has none: "not available", on a PC with a lease."""
    from modules import dhcp_lease_scanner
    _kernel_says(monkeypatch, [(1, "127.0.0.1", 8), (2, "192.168.1.9", 24, 3600), (3, "10.8.0.2", 24, 60)],
                 ("192.168.1.1", 2), {"192.168.1.1": "aa:bb:cc:dd:ee:ff"})
    monkeypatch.setattr(linux_net.time, "time", lambda: 1_800_000_000.7)
    assert linux_net.lease_ends() == {"192.168.1.9": 1_800_003_600, "10.8.0.2": 1_800_000_060}
    info = utils_net.get_dhcp_info()
    assert info["dhcp_enabled"] is True and info["dhcp_server"] == ""
    assert info["lease_expires"] == datetime.fromtimestamp(1_800_003_600).strftime("%Y-%m-%d %H:%M")
    assert [(lease.ip, lease.expires) for lease in dhcp_lease_scanner.scan()] == [
        ("192.168.1.9", 1_800_003_600), ("10.8.0.2", 1_800_000_060), ("192.168.1.1", dhcp_lease_scanner.EXPIRES_UNKNOWN)]
    _kernel_says(monkeypatch, [(2, "192.168.1.9", 24), (3, "10.8.0.2", 24, 60)], ("192.168.1.1", 2))
    assert utils_net.get_dhcp_info()["dhcp_enabled"] is None, "the address that leads to the internet has no end"


def test_a_linux_pc_without_a_network(monkeypatch, no_commands):
    _kernel_says(monkeypatch, [(1, "127.0.0.1", 8)])
    info = utils_net.get_network_info()
    assert (info["local_ips"], info["gateway"], info["gateway_mac"]) == ([], None, None)
    _kernel_says(monkeypatch, [(2, "10.8.0.2", 24)], ("", 2))        # a VPN: a way out without a router
    assert utils_net.get_network_info()["gateway"] is None


def test_linux_asks_the_commands_where_the_kernel_is_closed(monkeypatch, closed_kernel):
    said = {("ip", "-4"): "1: lo    inet 127.0.0.1/8 scope host lo\\       valid_lft forever preferred_lft forever\n"
                          "2: enp3s0    inet 192.168.1.9/24 brd 192.168.1.255 scope global dynamic noprefixroute enp3s0\\       valid_lft 3s\n",
            ("ip", "route"): "default via 192.168.1.1 dev enp3s0 proto dhcp metric 100\n",
            ("arp", "-n"): "192.168.1.1  ether  aa:bb:cc:dd:ee:ff  C  enp3s0\n"}
    monkeypatch.setattr(utils_net.platform, "system", lambda: "Linux")
    monkeypatch.setattr(linux_net.subprocess, "check_output", lambda cmd, **_k: said[tuple(cmd[:2])])
    info = utils_net.get_network_info()
    assert info["local_ips"] == [{"ip": "192.168.1.9", "mask": "24", "adapter": "enp3s0"}]
    assert (info["gateway"], info["gateway_mac"]) == ("192.168.1.1", "aa:bb:cc:dd:ee:ff")


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="asks this PC's own kernel")
def test_the_kernel_of_this_pc_answers():
    for entry in linux_net.addresses():
        assert entry["adapter"] and 0 < int(entry["mask"]) <= 32
    assert linux_net.gateway() is None or linux_net.gateway().count(".") == 3
    assert all(len(mac) == 17 for mac in linux_net.neighbours().values())
