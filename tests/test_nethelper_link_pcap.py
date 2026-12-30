"""nethelper/link_pcap.py with a stand-in for Npcap: what a driver does that the lab's libpcap never does.
With the real library: test_nethelper_real.py, and tools/packet_check.py on a real PC."""
from __future__ import annotations

import pytest

from nethelper import link_pcap
from nethelper.adapter import Adapter, CaptureError

WIFI = Adapter(r"\Device\NPF_{0}", "02:00:00:00:00:10", "192.168.1.9", 24, True)


class _Npcap:
    """Every function says 0, "it worked", but for what a test wants."""

    def __init__(self, activate, said=b""):
        self._activate, self._said, self.promiscuous, self.open = activate, said, None, 0

    def pcap_create(self, _name, _said):
        self.open += 1
        return 1

    def pcap_set_promisc(self, _p, on):
        self.promiscuous = bool(on)

    def pcap_activate(self, _p):
        return self._activate(self.promiscuous)

    def pcap_datalink(self, _p):
        return 1

    def pcap_geterr(self, _p):
        return self._said

    def pcap_close(self, _p):
        self.open -= 1

    def __getattr__(self, _name):
        return lambda *_a: 0


@pytest.fixture
def npcap(monkeypatch):
    def use(*how):
        library = _Npcap(*how)
        monkeypatch.setattr(link_pcap, "_pcap", lambda: library)
        return library
    return use


def test_a_wifi_driver_that_keeps_other_peoples_frames_to_itself(npcap):
    """"failed to set hardware filter to promiscuous mode": what goes to this PC and to everybody is still there."""
    library = npcap(lambda promiscuous: -1 if promiscuous else 0, b"failed to set hardware filter to promiscuous mode")
    s = link_pcap.FrameSocket(WIFI, "arp")
    assert library.promiscuous is False and library.open == 1
    s.close()
    assert library.open == 0


def test_a_warning_is_no_failure(npcap):
    library = npcap(lambda _promiscuous: 1)
    link_pcap.FrameSocket(WIFI, "arp").close()
    assert library.promiscuous is True and library.open == 0


@pytest.mark.parametrize("code, means", [(-1, "network"), (-8, "no_permission"), (-11, "no_permission")])
def test_an_adapter_that_cannot_be_opened_is_told_and_closed(npcap, code, means):
    library = npcap(lambda _promiscuous: code, b"no such device")
    with pytest.raises(CaptureError) as told:
        link_pcap.FrameSocket(WIFI, "frames")
    assert told.value.code == means and library.open == 0
