"""
Credential dialog and unsigned-plugin warning for hardware plugin registration.

Standalone functions — no dependency on HardwareIntegrationPage state.
"""
from __future__ import annotations

import time
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui.widgets.hub_card import _PluginConnectionTester, _instance_id
from ui.widgets.hub_helpers import (
    _load_user, _save_user, _validate_script, plugin_error_text, store_password,
)
from ui import worker_error_catalogue as WE
from ui.error_display import show_worker_error
from ui import styles as _s
from ui.dialog_utils import run_dialog, while_open
from workers.base_worker import keep_until_finished


def show_credential_dialog(
    parent: QWidget,
    name: str,
    default_ip: str,
    cred_label: str,
    plugin_path: str = "",
) -> tuple[bool, str]:
    """Credential dialog with live connection test.

    Shows IP + password fields, and a user name where the plugin signs in with one (its
    ``USERNAME``).  The primary button ("Test & Add") runs a live connection test in a
    background thread before accepting.  The dialog
    only closes with Accepted after a successful test, so the plugin is never
    registered when it cannot connect.

    Returns (accepted, confirmed_ip).  confirmed_ip is the IP the user
    actually entered (may differ from default_ip), or "" on cancel.
    """
    # Use the active top-level window so the dialog centers on the screen
    # rather than relative to the page widget (which may be inside a scroll area,
    # causing the dialog to appear partially off-screen).
    from PyQt6.QtWidgets import QApplication as _QApp
    _top = _QApp.activeWindow() or parent
    dlg = QDialog(_top)
    dlg.setWindowTitle(f"Set up {name}")
    dlg.setMinimumWidth(400)

    _field_ss = (
        f"background:{_s.BG_CARD}; color:{_s.TEXT_PRIMARY}; border:1px solid {_s.BORDER};"
        " border-radius:3px; padding:3px 6px; font-size:12px;"
    )
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(16, 16, 16, 12)
    lay.setSpacing(10)

    note = QLabel(f"Enter the connection details for <b>{name}</b>.")
    note.setTextFormat(Qt.TextFormat.RichText)
    _s.themed_ss(note, "color:{TEXT_PRIMARY}; font-size:12px;")
    note.setWordWrap(True)
    lay.addWidget(note)

    form = QFormLayout()
    form.setSpacing(6)

    ip_edit = QLineEdit(default_ip)
    ip_edit.setStyleSheet(_field_ss)
    ip_edit.setPlaceholderText("e.g. 192.168.1.1")
    form.addRow("IP Address", ip_edit)

    # "admin" is only the default: UniFi, ASUS and Synology ask for a name of your own at the first
    # start. It could only be changed by editing the plugin file.
    plugin_user = _validate_script(plugin_path)[2].get("username", "") if plugin_path else ""
    user_edit = QLineEdit(_load_user(_instance_id(plugin_path, default_ip)) or plugin_user)
    user_edit.setStyleSheet(_field_ss)
    user_edit.setPlaceholderText(plugin_user)

    pw_edit = QLineEdit()
    pw_edit.setEchoMode(QLineEdit.EchoMode.Password)
    pw_edit.setStyleSheet(_field_ss)
    pw_edit.setPlaceholderText(f"Device {cred_label.lower()}")
    if plugin_user:
        form.addRow("User name", user_edit)
    form.addRow(cred_label, pw_edit)
    lay.addLayout(form)

    keyring_note = QLabel("\U0001f512  Password saved to OS keychain — never written to disk")
    _s.themed_ss(keyring_note, "color:{TEXT_SECONDARY}; font-size:9px;")
    lay.addWidget(keyring_note)

    status_lbl = QLabel("")
    status_lbl.setWordWrap(True)
    status_lbl.setVisible(False)
    _s.themed_ss(status_lbl, "font-size:11px; color:{TEXT_SECONDARY}; padding:4px 0;")
    lay.addWidget(status_lbl)

    btn_row = QHBoxLayout()
    btn_row.setSpacing(8)
    btn_row.addStretch()

    cancel_btn = QPushButton("Cancel")
    _s.themed_ss(cancel_btn, "QPushButton {{ background:transparent; color:{TEXT_SECONDARY}; border:1px solid {BORDER};"
        " border-radius:3px; padding:5px 14px; font-size:12px; }}"
        "QPushButton:hover {{ color:{TEXT_PRIMARY}; }}"
        "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
    cancel_btn.clicked.connect(dlg.reject)
    btn_row.addWidget(cancel_btn)

    test_btn = QPushButton("Test && Add")
    test_btn.setDefault(True)
    _s.themed_ss(test_btn, "QPushButton {{ background:{ACCENT}; color:{WHITE}; border:none;"
        " border-radius:3px; padding:5px 18px; font-size:12px; font-weight:600; }}"
        "QPushButton:hover {{ background:{ACCENT_LITE}; color:{WHITE}; }}"
        "QPushButton:pressed {{ background:{ACCENT_DARK}; color:{WHITE}; }}"
        "QPushButton:disabled {{ background:{BORDER}; color:{TEXT_MUTED}; }}")
    btn_row.addWidget(test_btn)
    lay.addLayout(btn_row)

    skip_btn = QPushButton("Add Without Testing")
    skip_btn.setVisible(False)
    skip_btn.setToolTip(_s.safe_tooltip(
        "Device unreachable — save credentials now and add.\n"
        "The card will show an error until the device comes online."
    ))
    _s.themed_ss(skip_btn, "QPushButton {{ background:transparent; color:{TEXT_SECONDARY}; border:none;"
        " font-size:10px; padding:2px 0; text-decoration:underline; }}"
        "QPushButton:hover {{ color:{TEXT_PRIMARY}; }}"
        "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
    lay.addWidget(skip_btn, alignment=Qt.AlignmentFlag.AlignRight)

    def _set_status(msg: str, color: str) -> None:
        status_lbl.setText(msg)
        status_lbl.setStyleSheet(
            f"font-size:11px; color:{color}; padding:4px 0; background:transparent;"
        )
        status_lbl.setVisible(True)

    def _save_user_name(ip: str) -> None:
        if plugin_user:
            _save_user(_instance_id(plugin_path or ip, ip), user_edit.text().strip())

    def _save_and_accept() -> None:
        ip = ip_edit.text().strip()
        pw = pw_edit.text().strip()
        _save_user_name(ip)
        if pw:
            store_password(_instance_id(plugin_path or ip, ip), ip, pw)
        dlg.accept()

    def _run_test() -> None:
        ip = ip_edit.text().strip()
        pw = pw_edit.text().strip()
        if not ip:
            _set_status("Enter the device IP address.", _s.RED)
            return
        if not pw:
            _set_status(f"Enter the device {cred_label.lower()} to continue.", _s.RED)
            pw_edit.setFocus()
            return

        test_btn.setEnabled(False)
        cancel_btn.setEnabled(False)
        ip_edit.setEnabled(False)
        user_edit.setEnabled(False)
        pw_edit.setEnabled(False)
        skip_btn.setVisible(False)
        _set_status("Testing connection…  ⏳", _s.TEXT_SECONDARY)

        tester = _PluginConnectionTester(plugin_path or "", ip, pw, user=user_edit.text().strip())

        def _on_success(result: dict) -> None:
            _set_status(f"{_s.STATUS_ICON_OK}  Connected successfully — adding integration.",
                        _s.GREEN)
            _save_user_name(ip)
            store_password(_instance_id(plugin_path or ip, ip), ip, pw)     # not saved: the card says so
            # Cache the test result so the polling worker can show it immediately
            # on first start rather than waiting for the first full poll to complete.
            try:
                from ui.widgets.hub_helpers import _save_last_result
                iid = _instance_id(plugin_path or ip, ip)
                result.setdefault("clients", [])  # tester doesn't call get_clients()
                result["_instance_id"] = iid
                result["_ts"] = time.time()
                _save_last_result(iid, result)
            except Exception:
                pass  # non-fatal
            _t = QTimer(dlg)
            _t.setSingleShot(True)
            _t.timeout.connect(dlg.accept)
            _t.start(600)

        def _on_failure(msg: str) -> None:
            try:
                import keyring as _kr
                _kr.delete_password("NetSentinel/hardware", ip)
            except Exception:
                pass  # non-fatal
            text = plugin_error_text(msg)
            if text is None:  # unrecognised plugin text: fixed message, msg as detail (RULE-A2)
                _set_status("", _s.RED)  # colour + visible
                show_worker_error(status_lbl, msg, WE.PLUGIN_CONNECTION_TEST)
            else:
                # S9.1 -- the same failure of the same button must carry the same glyph as
                # the branch three lines up: show_worker_error() writes STATUS_ICON_WARN,
                # so a recognised plugin error used to read as a harder failure than an
                # unrecognised one purely because NetSentinel could explain it.
                _set_status(f"{_s.STATUS_ICON_WARN}  {text}", _s.RED)
            test_btn.setEnabled(True)
            cancel_btn.setEnabled(True)
            ip_edit.setEnabled(True)
            user_edit.setEnabled(True)
            pw_edit.setEnabled(True)
            test_btn.setText("Retry")
            skip_btn.setVisible(True)

        # Closing the window ends the test's interest, not its thread, which can wait for the
        # device for many seconds more.
        tester.success.connect(while_open(dlg, _on_success), Qt.ConnectionType.QueuedConnection)
        tester.failure.connect(while_open(dlg, _on_failure), Qt.ConnectionType.QueuedConnection)
        keep_until_finished(tester)
        tester.start()

    skip_btn.clicked.connect(_save_and_accept)
    test_btn.clicked.connect(_run_test)
    user_edit.returnPressed.connect(_run_test)
    pw_edit.returnPressed.connect(_run_test)

    result = run_dialog(dlg)
    confirmed_ip = ip_edit.text().strip()

    accepted = result == QDialog.DialogCode.Accepted
    return accepted, (confirmed_ip if accepted else "")


def show_unsigned_warning(parent: QWidget, path: str) -> bool:
    """One-time consent dialog shown before adding any non-bundled plugin.

    Returns True when the user clicks 'I understand - Add anyway'.
    """
    try:
        sz = Path(path).stat().st_size
        sz_str = f"{sz:,} bytes"
    except Exception:
        sz_str = "unknown size"

    dlg = QDialog(parent)
    dlg.setWindowTitle("Untrusted Plugin")
    dlg.setMinimumWidth(460)

    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(16, 16, 16, 12)
    lay.setSpacing(10)

    warn_lbl = QLabel(
        "<b>⚠  This plugin runs arbitrary Python code on your machine.</b><br><br>"
        "Only add scripts from sources you trust — for example, scripts you wrote "
        "yourself or obtained from a known community repository.<br><br>"
        "You will <b>not</b> see this warning again for this exact file."
    )
    warn_lbl.setTextFormat(Qt.TextFormat.RichText)
    warn_lbl.setWordWrap(True)
    _s.themed_ss(warn_lbl, "color:{TEXT_PRIMARY}; font-size:11px;")
    lay.addWidget(warn_lbl)

    path_lbl = QLabel(f"<b>Path:</b> {path}<br><b>Size:</b> {sz_str}")
    path_lbl.setTextFormat(Qt.TextFormat.RichText)
    path_lbl.setWordWrap(True)
    _s.themed_ss(path_lbl, "background:{BG_DARK}; color:{TEXT_SECONDARY}; font-size:10px; font-family:Consolas;"
        " border:1px solid {BORDER}; border-radius:3px; padding:6px;")
    lay.addWidget(path_lbl)

    btn_row = QHBoxLayout()
    btn_row.addStretch()

    cancel_btn = QPushButton("Cancel")
    _s.themed_ss(cancel_btn, "QPushButton {{ background:transparent; color:{TEXT_SECONDARY};"
        " border:1px solid {BORDER}; border-radius:3px; padding:5px 14px; }}"
        "QPushButton:hover {{ color:{TEXT_PRIMARY}; }}"
        "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
    cancel_btn.clicked.connect(dlg.reject)
    btn_row.addWidget(cancel_btn)

    proceed_btn = QPushButton("I understand — Add anyway")
    _s.themed_ss(proceed_btn, "QPushButton {{ background:{AMBER}; color:{TEXT_ON_FILL}; border:none;"
        " border-radius:3px; padding:5px 16px; font-weight:600; }}"
        "QPushButton:hover {{ background:{AMBER}; color:{TEXT_ON_FILL}; }}"
        "QPushButton:pressed {{ background:{AMBER}; color:{TEXT_ON_FILL}; }}")
    proceed_btn.clicked.connect(dlg.accept)
    btn_row.addWidget(proceed_btn)
    lay.addLayout(btn_row)

    return run_dialog(dlg) == QDialog.DialogCode.Accepted
