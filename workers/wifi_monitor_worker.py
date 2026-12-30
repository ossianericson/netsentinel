"""
WiFiMonitorWorker — QThread that puts a NIC into monitor mode via Npcap
and captures raw 802.11 management/probe/beacon frames.

Windows and macOS. On Linux there is no adapter to pick (nethelper/radio.py says why), and the page says so.

Signals
-------
frame_captured(dict)
    Emitted per frame. Keys: ts, frame_type, src, dst, ssid
error(str)
    Emitted on unrecoverable failure (e.g. Npcap missing, no interfaces).
status(str)
    Emitted with human-readable state changes.
unsupported(str)
    Emitted when monitor mode is unavailable on the selected interface.
    The caller should surface this as a soft warning, not an error.
"""
from __future__ import annotations

import logging
import sys
import time
from typing import Dict

from PyQt6.QtCore import QThread, pyqtSignal

from nethelper import link_pcap, radio
from nethelper.adapter import CaptureError

_log = logging.getLogger(__name__)

_WIRELESS = ("wi-fi", "wifi", "wlan", "wireless", "802.11")


def _adapters() -> Dict[str, str]:
    """{name for people: pcap's name}, the wireless ones first. Empty on Linux and without a driver."""
    if sys.platform.startswith("linux"):
        return {}
    try:
        found = link_pcap.user_names()
    except (CaptureError, OSError):
        _log.debug("the network adapters could not be listed", exc_info=True)
        return {}
    return dict(sorted(found.items(), key=lambda item: not any(w in item[0].lower() for w in _WIRELESS)))


class WiFiMonitorWorker(QThread):
    frame_captured = pyqtSignal(dict)
    error          = pyqtSignal(str)
    status         = pyqtSignal(str)
    unsupported    = pyqtSignal(str)

    def __init__(self, iface: str = "", parent=None):
        super().__init__(parent)
        self._iface   = iface
        self._running = False

    def stop(self) -> None:
        self._running = False

    def run(self) -> None:
        self._running = True
        adapters = _adapters()
        iface = self._iface or next(iter(adapters), "")
        if iface not in adapters:
            self.error.emit("No wireless interface found.")
            return

        self.status.emit(f"Starting monitor mode on {iface}…")
        try:
            handle = link_pcap.PcapHandle(adapters[iface], monitor=True)
            try:
                while self._running:
                    for frame, _size in handle.read(0.1):
                        self._tell(radio.read(frame))
            finally:
                handle.close()
            self.status.emit("Capture stopped.")
        except CaptureError as exc:
            _log.info("monitor mode on %s: %s: %s", iface, exc.code, exc)
            if exc.code == "no_driver":
                self.error.emit(f"Capture failed on {iface}: {exc}")
            else:
                self.unsupported.emit(
                    f"Monitor mode is not available on {iface}. The adapter or its driver has to support it, and "
                    "Npcap has to be installed with “Support raw 802.11 traffic”."
                )
        except Exception as exc:
            self.error.emit(f"Capture error: {exc}")

    def _tell(self, said) -> None:
        if said is None:
            return
        kind, sender, receiver, network = said
        self.frame_captured.emit({"ts": time.strftime("%H:%M:%S"), "frame_type": kind, "src": sender,
                                  "dst": receiver, "ssid": network})

    @staticmethod
    def list_interfaces() -> list[str]:
        return list(_adapters())
