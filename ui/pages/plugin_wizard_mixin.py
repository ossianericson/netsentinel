"""
_PluginWizardMixin — plugin template wizard for HardwareIntegrationPage.

Extracted from hardware_integration_page.py (S14-2).
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from ui.widgets.hub_card import _TEMPLATE
from ui import styles as _s
from ui.dialog_utils import run_dialog
from modules.plugin_tools import docstring_text, new_plugin_path, python_text

log = logging.getLogger(__name__)


def _open_in_editor(path: str) -> None:
    """Open a .py file for editing. Windows runs one that is merely opened, when Python is installed."""
    if sys.platform != "win32":
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        return
    try:
        try:
            os.startfile(path, "edit")
        except OSError:  # no program is set to edit these files
            subprocess.Popen(["notepad.exe", path])
    except OSError as exc:
        log.warning("Could not open %s in an editor: %s", path, exc)


class _PluginWizardMixin:
    """Provides the 'New Plugin' template wizard for HardwareIntegrationPage."""

    def _on_create_plugin(self) -> None:
        """P3-2: Template wizard — generate a new plugin .py from user-supplied fields."""
        from modules.utils import get_app_data_dir as _gad

        _field_ss = (
            f"background:{_s.BG_CARD}; color:{_s.TEXT_PRIMARY}; border:1px solid {_s.BORDER};"
            " border-radius:3px; padding:3px 6px; font-size:11px;"
        )

        dlg = QDialog(self)
        dlg.setWindowTitle("Create New Plugin")
        dlg.setMinimumWidth(480)

        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(16, 16, 16, 12)
        lay.setSpacing(10)

        intro = QLabel(
            "Fill in the fields below and NetSentinel will generate a plugin "
            "template ready for you to complete with your hardware's API calls."
        )
        intro.setWordWrap(True)
        _s.themed_ss(intro, "color:{TEXT_SECONDARY}; font-size:10px;")
        lay.addWidget(intro)

        form = QFormLayout()
        form.setSpacing(8)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        name_edit = QLineEdit()
        name_edit.setStyleSheet(_field_ss)
        name_edit.setPlaceholderText("e.g. ASUS RT-AX88U")
        form.addRow("Hardware name *", name_edit)

        type_combo = QComboBox()
        type_combo.addItems(["router", "modem", "ap", "switch", "other"])
        _s.themed_ss(type_combo, "QComboBox {{ background:{BG_CARD}; color:{TEXT_PRIMARY};"
            " border:1px solid {BORDER}; border-radius:3px; padding:3px 6px; font-size:11px; }}"
            "QComboBox:drop-down {{ border:none; }}")
        form.addRow("Hardware type *", type_combo)

        ip_edit = QLineEdit()
        ip_edit.setStyleSheet(_field_ss)
        ip_edit.setPlaceholderText("e.g. 192.168.1.1")
        form.addRow("Default IP *", ip_edit)

        cred_edit = QLineEdit()
        cred_edit.setStyleSheet(_field_ss)
        cred_edit.setText("Password")
        form.addRow("Credential label", cred_edit)

        pypi_edit = QLineEdit()
        pypi_edit.setStyleSheet(_field_ss)
        pypi_edit.setPlaceholderText("e.g. fritzconnection  (leave blank if none)")
        form.addRow("PyPI package", pypi_edit)

        author_edit = QLineEdit()
        author_edit.setStyleSheet(_field_ss)
        author_edit.setPlaceholderText("optional — shown in plugin catalog")
        form.addRow("Author", author_edit)

        lay.addLayout(form)

        try:
            dest_dir = _gad() / "plugins"
        except Exception:
            dest_dir = Path.home() / ".netsentinel" / "plugins"
        path_lbl = QLabel("")
        _s.themed_ss(path_lbl, "color:{TEXT_MUTED}; font-size:9px; font-family:Consolas;")
        path_lbl.setWordWrap(True)
        lay.addWidget(path_lbl)

        def _update_path_preview(*_):
            raw = name_edit.text().strip()
            slug = (
                raw.lower()
                .replace(" ", "_")
                .replace("-", "_")
                .replace("/", "_")
            )
            slug = "".join(c for c in slug if c.isalnum() or c == "_")
            slug = slug or "my_plugin"
            path_lbl.setText(f"Will be created at: {new_plugin_path(dest_dir, slug, '_plugin')}")

        name_edit.textChanged.connect(_update_path_preview)
        _update_path_preview()

        status_lbl = QLabel("")
        _s.themed_ss(status_lbl, "color:{RED}; font-size:10px;")
        status_lbl.setVisible(False)
        lay.addWidget(status_lbl)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancel")
        _s.themed_ss(cancel_btn, "QPushButton {{ background:transparent; color:{TEXT_SECONDARY};"
            " border:1px solid {BORDER}; border-radius:3px; padding:5px 14px; }}"
            "QPushButton:hover {{ color:{TEXT_PRIMARY}; }}"
            "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
        cancel_btn.clicked.connect(dlg.reject)
        btn_row.addWidget(cancel_btn)

        create_btn = QPushButton("Create Plugin")
        create_btn.setDefault(True)
        _s.themed_ss(create_btn, "QPushButton {{ background:{ACCENT}; color:{WHITE}; border:none;"
            " border-radius:3px; padding:5px 18px; font-size:12px; font-weight:600; }}"
            "QPushButton:hover {{ background:{ACCENT_LITE}; color:{WHITE}; }}"
            "QPushButton:pressed {{ background:{ACCENT_DARK}; color:{WHITE}; }}"
            "QPushButton:disabled {{ background:{BORDER}; color:{TEXT_MUTED}; }}")
        btn_row.addWidget(create_btn)
        lay.addLayout(btn_row)

        _created_path: list[str] = []

        def _on_create() -> None:
            hw_name    = name_edit.text().strip()
            hw_type    = type_combo.currentText()
            hw_ip      = ip_edit.text().strip()
            cred_label = cred_edit.text().strip() or "Password"
            pypi_pkg   = pypi_edit.text().strip()
            author     = author_edit.text().strip()

            if not hw_name:
                status_lbl.setText("Hardware name is required.")
                status_lbl.setVisible(True)
                return
            if not hw_ip:
                status_lbl.setText("Default IP is required.")
                status_lbl.setVisible(True)
                return

            slug = (
                hw_name.lower()
                .replace(" ", "_")
                .replace("-", "_")
                .replace("/", "_")
            )
            slug = "".join(c for c in slug if c.isalnum() or c == "_") or "my_plugin"

            content = _TEMPLATE
            content = content.replace(
                'Hardware: <YOUR HARDWARE NAME>', f'Hardware: {docstring_text(hw_name)}'
            )
            content = content.replace(
                'Author:   <YOUR NAME>', f'Author:   {docstring_text(author or "Unknown")}'
            )
            content = content.replace(
                'HARDWARE_NAME = "My Router XYZ"     # displayed in the app',
                f'HARDWARE_NAME = {python_text(hw_name)}',
            )
            content = content.replace(
                'HARDWARE_TYPE = "router"            # router | modem | ap | switch | other',
                f'HARDWARE_TYPE = "{hw_type}"',
            )
            content = content.replace(
                'HARDWARE_IP   = "192.168.1.1"       # your device\'s LAN address',
                f'HARDWARE_IP   = {python_text(hw_ip)}',
            )

            extra_consts = ""
            if pypi_pkg:
                extra_consts += f'\nPYPI_PACKAGE    = {python_text(pypi_pkg)}'
            extra_consts += f'\nCREDENTIAL_LABEL = {python_text(cred_label)}'
            if extra_consts:
                content = content.replace(
                    '\n# ── Credentials',
                    extra_consts + '\n\n# ── Credentials',
                )

            try:
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest = new_plugin_path(dest_dir, slug, "_plugin")
                dest.write_text(content, encoding="utf-8")
                _created_path.append(str(dest))
                dlg.accept()
            except Exception as exc:
                log.warning("Plugin template file creation failed: %s", exc)
                status_lbl.setText(
                    "Failed to create file — check that the destination folder is writable and try again."
                )
                status_lbl.setVisible(True)

        create_btn.clicked.connect(_on_create)

        if run_dialog(dlg) != QDialog.DialogCode.Accepted or not _created_path:
            return

        created = _created_path[0]
        self._set_status(
            f"Plugin created: {Path(created).name}  "
            "— click ＋ Add Integration to import it.",
            error=False,
        )

        msg = QMessageBox(self)
        msg.setWindowTitle("Plugin Created")
        msg.setText(
            f"<b>{Path(created).name}</b> has been created.<br><br>"
            f"Path: <code>{created}</code><br><br>"
            "Open the file in your default editor to complete the API code, "
            "then click <b>＋ Add Integration</b> to import it."
        )
        msg.setTextFormat(Qt.TextFormat.RichText)
        open_btn = msg.addButton("Open in editor", QMessageBox.ButtonRole.ActionRole)
        msg.addButton("Close", QMessageBox.ButtonRole.RejectRole)
        run_dialog(msg)
        if msg.clickedButton() == open_btn:
            _open_in_editor(created)
