"""
Network Documentation Page — one-click "Document My Network".

Generates a self-contained HTML file that includes:
  • Network topology diagram (PNG snapshot from the topology widget)
  • Full device inventory table
  • Open port inventory (from last port scan, if available)
  • TLS certificate inventory (from cert monitor, if available)

The page keeps a reference to whatever data was last collected by the
dashboard and passes it to net_doc_generator.generate_network_doc().
"""

from __future__ import annotations

import datetime
import tempfile
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional

from PyQt6.QtCore import Qt, QThread, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import (
    QCheckBox, QFileDialog, QFrame, QHBoxLayout, QLabel,
    QPlainTextEdit, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from modules.app_paths import user_home
from ui import styles as _s
from ui import worker_error_catalogue as WE
from ui.error_display import (
    export_failed, record_worker_error, show_worker_error, worker_error_text,
)


# ── Background generation worker ─────────────────────────────────────────────

class _GenWorker(QThread):
    """Runs generate_network_doc() off the main thread."""

    finished = pyqtSignal(str)   # path to generated file
    error    = pyqtSignal(str)

    def __init__(self, devices, port_data, cert_data, topology_png, parent=None):
        super().__init__(parent)
        self._devices      = devices
        self._port_data    = port_data
        self._cert_data    = cert_data
        self._topology_png = topology_png

    def run(self) -> None:
        try:
            from modules.net_doc_generator import generate_network_doc
            path = generate_network_doc(
                devices      = self._devices,
                port_data    = self._port_data,
                cert_data    = self._cert_data,
                topology_png = self._topology_png,
            )
            self.finished.emit(str(path))
        except Exception as exc:
            self.error.emit(str(exc))


# ── Card helper ───────────────────────────────────────────────────────────────

def _card(title: str) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("card")
    _s.themed_ss(frame, "QFrame#card {{ background:{BG_CARD}; border:1px solid {BORDER}; border-radius:{CARD_RADIUS}; }}")
    outer = QVBoxLayout(frame)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)
    hdr = QFrame()
    hdr.setFixedHeight(32)
    _s.themed_ss(hdr, "background:{BG_CARD}; border-bottom:1px solid {CARD_HDR_BORDER}; border-radius:0px;")
    hdr_lay = QHBoxLayout(hdr)
    hdr_lay.setContentsMargins(12, 0, 10, 0)
    t = QLabel(title.upper())
    _s.themed_ss(t, "color:{TEXT_PRIMARY}; font-weight:bold; font-size:11px;"
        " letter-spacing:0.5px; background:transparent; border:none;")
    hdr_lay.addWidget(t)
    hdr_lay.addStretch()
    outer.addWidget(hdr)
    body = QVBoxLayout()
    body.setContentsMargins(12, 10, 12, 10)
    body.setSpacing(6)
    outer.addLayout(body, 1)
    return frame, body


def _kpi(label: str, value: str) -> QWidget:
    w = QFrame()
    _s.themed_ss(w, "QFrame {{ background:{BG_CARD}; border:1px solid {BORDER};"
        " border-left:3px solid {ACCENT}; border-radius:0px; }}")
    lay = QVBoxLayout(w)
    lay.setContentsMargins(10, 6, 10, 6)
    lay.setSpacing(0)
    lbl = QLabel(label.upper())
    _s.themed_ss(lbl, "color:{TEXT_MUTED}; font-size:9px; font-weight:bold; border:none; background:transparent;")
    val = QLabel(value)
    _s.themed_ss(val, "color:{TEXT_PRIMARY}; font-size:18px; font-weight:bold; border:none; background:transparent;")
    lay.addWidget(lbl)
    lay.addWidget(val)
    return w


# ── Main page ─────────────────────────────────────────────────────────────────

class NetworkDocPage(QWidget):
    """
    One-click network documentation generator page.

    Call set_scan_data(devices, port_data, cert_data, topology_widget)
    from the dashboard after each scan to keep the data fresh.
    """

    scan_requested = pyqtSignal()  # emitted by the empty-state CTA; wire to _start_full_scan

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._devices:     List[Dict] = []
        self._port_data:   Dict[str, List] = {}
        self._cert_data:   List[Dict] = []
        self._topo_widget: Optional[Any]  = None   # TopologyWidget ref
        self._last_path:   Optional[str]  = None
        self._worker:      Optional[_GenWorker] = None
        self._setup_ui()

    # ── UI construction ───────────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        # Page header
        title = QLabel("Network Documentation")
        _s.themed_ss(title, "color:{TEXT_PRIMARY}; font-size:18px; font-weight:bold;"
            " background:transparent; border:none;")
        sub = QLabel(
            "Generate a self-contained HTML report — topology diagram, "
            "device inventory, open ports, and certificate expiry"
        )
        _s.themed_ss(sub, "color:{TEXT_SECONDARY}; font-size:11px;"
            " background:transparent; border:none; padding:0 0 4px 0;")
        root.addWidget(title)
        root.addWidget(sub)

        # Content stack: page 0 = empty state, page 1 = data content
        self._content_stack = QStackedWidget()

        # ── Page 0: empty state ────────────────────────────────────────────────
        _empty_w = QWidget()
        _el = QVBoxLayout(_empty_w)
        _el.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _el.setSpacing(10)
        _el.setContentsMargins(40, 60, 40, 60)

        _icon_lbl = QLabel("⊟")
        _icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _s.themed_ss(_icon_lbl, "font-size:40px; color:{BORDER}; background:transparent; border:none;")
        _desc_lbl = QLabel(
            "Run a scan to discover devices, open ports, and certificates, then generate "
            "a full network inventory document."
        )
        _desc_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _desc_lbl.setWordWrap(True)
        _desc_lbl.setMinimumWidth(420)      # the centred column is as wide as its widest widget
        _s.themed_ss(_desc_lbl, "color:{TEXT_SECONDARY}; font-size:11px; background:transparent; border:none;")
        _btn_cta = QPushButton("Scan && Document")
        _btn_cta.setObjectName("btnScan")
        _btn_cta.setFixedHeight(34)
        _btn_cta.clicked.connect(self.scan_requested.emit)
        _el.addWidget(_icon_lbl)
        _el.addSpacing(4)
        _el.addWidget(_desc_lbl)
        _el.addSpacing(8)
        _el.addWidget(_btn_cta, alignment=Qt.AlignmentFlag.AlignCenter)
        self._content_stack.addWidget(_empty_w)

        # ── Page 1: content ────────────────────────────────────────────────────
        _content_w = QWidget()
        _cl = QVBoxLayout(_content_w)
        _cl.setContentsMargins(0, 0, 0, 0)
        _cl.setSpacing(8)

        # KPI tiles
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        self._kpi_devices = _kpi("Devices", "0")
        self._kpi_ports   = _kpi("Open Ports", "0")
        self._kpi_certs   = _kpi("Certificates", "0")
        for w in (self._kpi_devices, self._kpi_ports, self._kpi_certs):
            kpi_row.addWidget(w, 1)
        _cl.addLayout(kpi_row)

        # Options card
        opt_frame, opt_body = _card("Report Contents")
        _chk_qss = (
            "QCheckBox {{ color:{TEXT_PRIMARY}; font-size:11px; }}"
            "QCheckBox::indicator {{ width:13px; height:13px; border:1px solid {BORDER};"
            " border-radius:2px; background:{BG_CARD}; }}"
            "QCheckBox::indicator:checked {{ background:{ACCENT}; border-color:{ACCENT}; }}"
        )
        self._chk_topo  = QCheckBox("Network topology diagram (PNG snapshot)")
        self._chk_inv   = QCheckBox("Device inventory table")
        self._chk_ports = QCheckBox("Open port inventory (requires port scan)")
        self._chk_certs = QCheckBox("TLS certificate inventory (requires cert scan)")
        for c in (self._chk_topo, self._chk_inv, self._chk_ports, self._chk_certs):
            c.setChecked(True)
            _s.themed_ss(c, _chk_qss)
            opt_body.addWidget(c)
        _cl.addWidget(opt_frame)

        # Action row
        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self._btn_generate = QPushButton("▣  Generate Network Doc")
        self._btn_generate.setObjectName("btnScan")
        self._btn_generate.setFixedHeight(34)
        self._btn_generate.setMinimumWidth(200)
        self._btn_generate.clicked.connect(self._generate)
        self._btn_open = QPushButton("Open in Browser")
        self._btn_open.setFixedHeight(34)
        self._btn_open.setEnabled(False)
        self._btn_open.clicked.connect(self._open_in_browser)
        _secondary_btn_ss = (
            "QPushButton {{ background:{BG_CARD}; color:{TEXT_PRIMARY};"
            " border:1px solid {BORDER}; border-radius:2px; padding:0 16px; font-size:12px; }}"
            "QPushButton:hover {{ background:{ACCENT}; color:{WHITE}; border-color:{ACCENT}; }}"
            "QPushButton:disabled {{ color:{TEXT_MUTED}; }}"
            "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}"
        )
        _s.themed_ss(self._btn_open, _secondary_btn_ss)
        self._btn_save_as = QPushButton("Save As…")
        self._btn_save_as.setFixedHeight(34)
        self._btn_save_as.setEnabled(False)
        self._btn_save_as.clicked.connect(self._save_as)
        _s.themed_ss(self._btn_save_as, _secondary_btn_ss)
        self._status_lbl = QLabel("")
        _s.themed_ss(self._status_lbl, "color:{TEXT_SECONDARY}; font-size:11px; background:transparent; border:none;")
        action_row.addWidget(self._btn_generate)
        action_row.addWidget(self._btn_open)
        action_row.addWidget(self._btn_save_as)
        action_row.addWidget(self._status_lbl, 1)
        _cl.addLayout(action_row)

        # Log card
        log_frame, log_body = _card("Generation Log")
        self._log = QPlainTextEdit()
        self._log.setReadOnly(True)
        _s.themed_ss(self._log, "QPlainTextEdit {{ background:{BG_CARD}; color:{TEXT_PRIMARY};"
            " font-size:11px; border:none; padding:4px 8px; }}")
        self._log.setMaximumBlockCount(500)
        log_body.addWidget(self._log)
        _cl.addWidget(log_frame, 1)

        self._content_stack.addWidget(_content_w)
        root.addWidget(self._content_stack, 1)

    # ── Data injection ────────────────────────────────────────────────────────

    def set_scan_data(
        self,
        devices:      List[Dict],
        port_data:    Dict[str, List],
        cert_data:    List[Dict],
        topo_widget=None,
    ) -> None:
        """Call from the dashboard after each scan to refresh the source data."""
        self._devices   = devices   or []
        self._port_data = port_data or {}
        self._cert_data = cert_data or []
        self._topo_widget = topo_widget
        if self._devices:
            self._content_stack.setCurrentIndex(1)
        n_ports = sum(len(v) for v in self._port_data.values())
        # Update KPI tiles
        for kpi, val in [
            (self._kpi_devices, str(len(self._devices))),
            (self._kpi_ports,   str(n_ports)),
            (self._kpi_certs,   str(len(self._cert_data))),
        ]:
            kpi.findChild(QLabel, options=Qt.FindChildOption.FindDirectChildrenOnly)
            # Simpler: walk children
            for child in kpi.findChildren(QLabel):
                if child.text().lstrip("-").isdigit() or child.text() == "0":
                    child.setText(val)
                    break

    def _refresh_kpis(self) -> None:
        n_ports = sum(len(v) for v in self._port_data.values())
        self._update_kpi(self._kpi_devices, str(len(self._devices)))
        self._update_kpi(self._kpi_ports,   str(n_ports))
        self._update_kpi(self._kpi_certs,   str(len(self._cert_data)))

    def _update_kpi(self, tile: QWidget, value: str) -> None:
        labels = tile.findChildren(QLabel)
        # second label is the value (first is the capitalized header)
        if len(labels) >= 2:
            labels[1].setText(value)

    # ── Generation ────────────────────────────────────────────────────────────

    @pyqtSlot()
    def _generate(self) -> None:
        if self._worker and self._worker.isRunning():
            return

        self._btn_generate.setEnabled(False)
        self._btn_generate.setText("⏳  Generating…")
        self._status_lbl.setText("")
        self._log.appendPlainText(
            f"\n── Generating at {datetime.datetime.now().strftime('%H:%M:%S')} ──"
        )
        self._refresh_kpis()

        # Build optional topology PNG
        topology_png: Optional[Path] = None
        if self._chk_topo.isChecked() and self._topo_widget is not None:
            try:
                tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
                tmp.close()
                topology_png = Path(tmp.name)
                self._topo_widget._fig.savefig(
                    str(topology_png), dpi=144, bbox_inches="tight",
                    facecolor=self._topo_widget._fig.get_facecolor(),
                )
                self._log.appendPlainText("  ✓ Topology snapshot saved")
            except Exception as exc:
                # A log pane has no per-line tooltip: the raw text goes to the app log.
                self._log.appendPlainText(f"  {worker_error_text(WE.TOPOLOGY_SNAPSHOT, exc)}")
                record_worker_error(WE.TOPOLOGY_SNAPSHOT, exc)
                topology_png = None

        devices   = self._devices   if self._chk_inv.isChecked()   else []
        port_data = self._port_data if self._chk_ports.isChecked() else {}
        cert_data = self._cert_data if self._chk_certs.isChecked() else []

        self._log.appendPlainText(
            f"  Devices: {len(devices)}  "
            f"Open ports: {sum(len(v) for v in port_data.values())}  "
            f"Certs: {len(cert_data)}"
        )

        self._worker = _GenWorker(devices, port_data, cert_data, topology_png, parent=self)
        self._worker.finished.connect(self._on_done)
        self._worker.error.connect(self._on_error)
        self._worker.start()

    @pyqtSlot(str)
    def _on_done(self, path: str) -> None:
        self._last_path = path
        self._btn_generate.setEnabled(True)
        self._btn_generate.setText("▣  Generate Network Doc")
        self._btn_open.setEnabled(True)
        self._btn_save_as.setEnabled(True)
        self._status_lbl.setText(f"✓  Saved: {path}")
        self._log.appendPlainText(f"  ✓ Report written: {path}")
        self._log.appendPlainText("── Done ──\n")

    @pyqtSlot(str)
    def _on_error(self, msg: str) -> None:
        self._btn_generate.setEnabled(True)
        self._btn_generate.setText("▣  Generate Network Doc")
        show_worker_error(self._status_lbl, msg, WE.NETWORK_DOC)
        self._log.appendPlainText(f"  {worker_error_text(WE.NETWORK_DOC)}")

    @pyqtSlot()
    def _open_in_browser(self) -> None:
        if self._last_path:
            webbrowser.open(Path(self._last_path).as_uri())

    @pyqtSlot()
    def _save_as(self) -> None:
        if not self._last_path:
            return
        dest, _ = QFileDialog.getSaveFileName(
            self, "Save Network Doc",
            str(user_home() / "network_documentation.html"),
            "HTML files (*.html);;All files (*)",
            options=QFileDialog.Option.DontUseNativeDialog,
        )
        if dest:
            import shutil
            try:
                shutil.copy2(self._last_path, dest)
            except OSError as exc:
                export_failed(exc, WE.EXPORT_NETWORK_DOC, retry=self._save_as)
            else:
                self._status_lbl.setText(f"Saved to: {dest}")
