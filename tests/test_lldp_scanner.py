"""
tests/test_lldp_scanner.py — RULE-T1 (module import + behaviour) and
RULE-T2 (worker start/stop lifecycle) for Sprint 5 LLDP discovery.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest


# ── RULE-T1: module import ────────────────────────────────────────────────────

def test_lldp_scanner_imports():
    """modules.lldp_scanner must import cleanly without runtime dependencies."""
    from modules.lldp_scanner import LldpNeighbor, scan_lldp_neighbors
    assert LldpNeighbor is not None
    assert scan_lldp_neighbors is not None


def test_lldp_neighbor_dataclass():
    """LldpNeighbor must accept all required fields and compute is_infrastructure."""
    from modules.lldp_scanner import LldpNeighbor

    nb = LldpNeighbor(
        local_ip="192.168.1.5",
        neighbor_ip="192.168.1.1",
        neighbor_hostname="core-sw-01",
        neighbor_port="Gi0/1",
        ttl=120,
        chassis_id="aa:bb:cc:dd:ee:ff",
        capabilities=["bridge", "router"],
    )
    assert nb.is_infrastructure is True

    nb2 = LldpNeighbor(
        local_ip="", neighbor_ip="", neighbor_hostname="phone",
        neighbor_port="eth0", ttl=30, chassis_id="11:22:33:44:55:66",
        capabilities=["telephone"],
    )
    assert nb2.is_infrastructure is False


def test_parse_lldp_tlvs_chassis_mac():
    """_parse_lldp_tlvs must extract Chassis ID (MAC subtype 4) correctly."""
    from modules.lldp_scanner import _parse_lldp_tlvs

    mac = bytes([0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF])
    # TLV type=1 (chassis), length=7 (1 subtype + 6 mac), subtype=4
    header = ((1 << 9) | 7).to_bytes(2, "big")
    tlv    = header + bytes([4]) + mac
    # End TLV
    end    = bytes([0, 0])

    result = _parse_lldp_tlvs(tlv + end)
    assert result["chassis_id"] == "aa:bb:cc:dd:ee:ff"


def test_parse_lldp_tlvs_system_name():
    """_parse_lldp_tlvs must extract System Name TLV (type 5)."""
    from modules.lldp_scanner import _parse_lldp_tlvs

    name  = b"core-switch"
    length = len(name)
    header = ((5 << 9) | length).to_bytes(2, "big")
    tlv    = header + name
    end    = bytes([0, 0])

    result = _parse_lldp_tlvs(tlv + end)
    assert result["sys_name"] == "core-switch"


def test_parse_lldp_tlvs_capabilities():
    """_parse_lldp_tlvs must decode system capabilities bits (bridge + router)."""
    from modules.lldp_scanner import _parse_lldp_tlvs

    # type=7, length=4: sys_cap=0x0014, enabled_cap=0x0014 (bits 2 and 4 = bridge, router)
    sys_cap = 0x0014
    ena_cap = 0x0014
    payload = sys_cap.to_bytes(2, "big") + ena_cap.to_bytes(2, "big")
    header  = ((7 << 9) | 4).to_bytes(2, "big")
    tlv     = header + payload
    end     = bytes([0, 0])

    result = _parse_lldp_tlvs(tlv + end)
    assert "bridge" in result["capabilities"]
    assert "router" in result["capabilities"]


def test_parse_lldp_tlvs_mgmt_ipv4():
    """_parse_lldp_tlvs must extract management IPv4 address from TLV type 8."""
    from modules.lldp_scanner import _parse_lldp_tlvs

    # addr_str_len=5 (1 subtype + 4 ip bytes), subtype=1 (IPv4), ip=10.0.0.1
    ip_bytes = bytes([10, 0, 0, 1])
    value    = bytes([5, 1]) + ip_bytes + bytes([1, 1, 0, 0, 0, 0])  # ifnumber etc.
    length   = len(value)
    header   = ((8 << 9) | length).to_bytes(2, "big")
    tlv      = header + value
    end      = bytes([0, 0])

    result = _parse_lldp_tlvs(tlv + end)
    assert result["mgmt_ip"] == "10.0.0.1"


def test_parse_lldp_tlvs_truncated():
    """_parse_lldp_tlvs must handle truncated or malformed payloads gracefully."""
    from modules.lldp_scanner import _parse_lldp_tlvs

    # Pass garbage bytes — must not raise
    result = _parse_lldp_tlvs(b"\x00\xFF\xAB")
    assert isinstance(result["capabilities"], list)


def test_scan_lldp_neighbors_that_cannot_listen_is_not_an_empty_network(monkeypatch):
    """No driver, or no right: "no neighbors" would be an answer that nobody has (RULE-SURF1)."""
    from modules import lldp_scanner
    from tests._frames import DeadCapture
    monkeypatch.setattr(lldp_scanner, "Capture", DeadCapture)
    monkeypatch.setattr(lldp_scanner, "_get_local_ip", lambda _iface: "192.168.1.10")
    with pytest.raises(PermissionError):
        lldp_scanner.scan_lldp_neighbors("eth0", timeout=1)


def test_two_switches_and_a_phone_from_real_frames(monkeypatch):
    """Frames built by scapy's own LLDP layer. Each neighbor is listed once, however often it speaks."""
    lldp = pytest.importorskip("scapy.contrib.lldp")
    from scapy.all import Ether

    from modules import lldp_scanner
    from tests._frames import feed

    def frame(mac, name, port, address, **able):
        return bytes(
            Ether(src=mac, dst="01:80:c2:00:00:0e", type=0x88CC)
            / lldp.LLDPDUChassisID(subtype=4, id=mac) / lldp.LLDPDUPortID(subtype=5, id=port)
            / lldp.LLDPDUTimeToLive(ttl=120) / lldp.LLDPDUSystemName(system_name=name)
            / lldp.LLDPDUSystemCapabilities(**{f"{k}_available": 1 for k in able}, **{f"{k}_enabled": 1 for k in able})
            / lldp.LLDPDUManagementAddress(management_address_subtype=1, management_address=bytes(map(int, address.split("."))),
                                           interface_numbering_subtype=2, interface_number=1)
            / lldp.LLDPDUEndOfLLDPDU())
    core = frame("00:11:22:33:44:01", "core-sw", "Gi0/1", "192.168.1.2", mac_bridge=1, router=1)
    desk = frame("00:11:22:33:44:02", "desk-phone", "1", "192.168.1.30", telephone=1)
    said: list = []
    monkeypatch.setattr(lldp_scanner, "Capture", feed(core, desk, core, core))
    monkeypatch.setattr(lldp_scanner, "_get_local_ip", lambda _iface: "192.168.1.10")
    found = lldp_scanner.scan_lldp_neighbors("eth0", timeout=6, progress_cb=said.append)
    assert [(n.neighbor_hostname, n.neighbor_ip, n.neighbor_port, n.chassis_id, n.ttl, n.is_infrastructure) for n in found] == [
        ("core-sw", "192.168.1.2", "Gi0/1", "00:11:22:33:44:01", 120, True),
        ("desk-phone", "192.168.1.30", "1", "00:11:22:33:44:02", 120, False)]
    assert found[0].capabilities == ["bridge", "router"] and found[0].local_ip == "192.168.1.10"
    assert said == ["LLDP: listening on eth0 for 6s…", "LLDP: 4 frame(s), 3s remaining…"]


def test_an_announcement_becomes_a_neighbor():
    """The parts of one LLDP announcement, put together by hand."""
    from modules.lldp_scanner import LldpNeighbor, _parse_lldp_tlvs

    # Build a synthetic LLDP TLV payload
    def _tlv(t, v):
        h = ((t << 9) | len(v)).to_bytes(2, "big")
        return h + v

    mac_bytes = bytes([0x00, 0x11, 0x22, 0x33, 0x44, 0x55])
    payload = (
        _tlv(1, b"\x04" + mac_bytes)          # chassis id = MAC
        + _tlv(2, b"\x05" + b"GigEth0")       # port id
        + _tlv(3, bytes([0, 120]))              # TTL=120
        + _tlv(5, b"my-switch")                # sys name
        + _tlv(7, (0x0004).to_bytes(2, "big") + (0x0004).to_bytes(2, "big"))  # bridge
        + bytes([0, 0])                         # end
    )

    result = _parse_lldp_tlvs(payload)
    assert result["sys_name"] == "my-switch"
    assert result["chassis_id"] == "00:11:22:33:44:55"
    assert "bridge" in result["capabilities"]
    assert result["ttl"] == 120

    nb = LldpNeighbor(
        local_ip="192.168.1.10",
        neighbor_ip=result["mgmt_ip"],
        neighbor_hostname=result["sys_name"],
        neighbor_port=result["port_id"],
        ttl=result["ttl"],
        chassis_id=result["chassis_id"],
        capabilities=result["capabilities"],
    )
    assert nb.is_infrastructure is True


# ── RULE-T2: worker lifecycle ─────────────────────────────────────────────────

import importlib.util as _ilu
_HAS_QT = _ilu.find_spec("PyQt6.QtWidgets") is not None
del _ilu


@pytest.mark.skipif(not _HAS_QT, reason="PyQt6 not available")
def test_lldp_worker_lifecycle(qt_app):
    """LldpWorker must start, run briefly, and stop cleanly (RULE-T2)."""
    from PyQt6.QtWidgets import QApplication
    from workers.lldp_worker import LldpWorker

    with patch("workers.lldp_worker.LldpWorker.run", autospec=True) as _run:
        _run.return_value = None  # no-op run so the thread exits immediately

        worker = LldpWorker(iface="eth0")
        worker.start()
        finished = worker.wait(2000)

        assert finished or not worker.isRunning()

        try:
            worker.deleteLater()
        except RuntimeError:
            pass  # non-fatal — already collected
        app = QApplication.instance()
        if app:
            for _ in range(3):
                app.processEvents()


@pytest.mark.skipif(not _HAS_QT, reason="PyQt6 not available")
def test_lldp_worker_no_admin_emits_empty_result(qt_app):
    """LldpWorker must emit result_ready([]) when not running as admin."""
    from PyQt6.QtWidgets import QApplication
    from workers.lldp_worker import LldpWorker

    received: list = []

    with patch("modules.utils.is_admin", return_value=False):
        worker = LldpWorker(iface="eth0")
        worker.result_ready.connect(received.append)
        worker.start()
        worker.wait(3000)

    # Deliver queued cross-thread signals to the main thread
    app = QApplication.instance()
    if app:
        for _ in range(5):
            app.processEvents()

    assert received == [[]]  # exactly one empty-list emission

    try:
        worker.deleteLater()
    except RuntimeError:
        pass  # non-fatal
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()
