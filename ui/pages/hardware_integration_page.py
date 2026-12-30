"""
HardwareIntegrationPage — Hardware Hub

Primary view: live status cards for every imported hardware plugin.
Each card auto-refreshes on a configurable interval, shows key metrics,
and expands to a full signal/topology detail panel (v2.1).

Secondary view: collapsible "How to write a plugin" guide (steps 1-4).

Plugin interface contract
─────────────────────────
  Required at module level:
    HARDWARE_NAME: str
    HARDWARE_TYPE: str   ("router" | "modem" | "ap" | "switch" | "other")
    get_info()  -> dict
    get_status() -> dict

  Optional:
    get_clients() -> list[dict]

Scripts are stored as file paths in QSettings("NetSentinel","NetSentinel")
under the key  hardware/custom_scripts.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Dict, Optional

from PyQt6.QtCore import Qt, QFileSystemWatcher, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from workers.base_worker import let_go
from workers.plugin_polling_worker import PluginPollingWorker

from ui.widgets.hub_card import (
    HubCard, PipInstallDialog,
    _btn, _instance_id,
    _validate_script,
    _load_instances, _save_instances,
    _is_consented, _record_consent,
    _migrate_stale_paths,
    refresh_stale_bundled_plugins,
    _load_last_result, _save_last_result,
    _record_success, _record_error, _reset_health,
    _load_instance_config,
    _classify_error,
    # Re-exported for test compatibility
    _path_hash, _load_paths, _save_paths,  # noqa: F401
    _CommunityIndexThread, _CommunityDownloadThread,  # noqa: F401
    _ModemDetailPanel, _RouterDetailPanel, _safe_set_text,  # noqa: F401
    _CIRCUIT_BREAK_THRESHOLD, _DEGRADED_HOURS, _load_health, _save_health,  # noqa: F401
)
from ui.widgets.hub_helpers import (
    _adopt_credentials, _load_user, can_add_libraries, forget_password, missing_library_text,
    plugin_error_text,
)
from ui import worker_error_catalogue as WE
from ui.error_display import show_worker_error, worker_error_text
from ui.pages.plugin_guide import PluginGuide
from ui.widgets.credential_dialog import show_credential_dialog, show_unsigned_warning
from ui.pages.plugin_wizard_mixin import _PluginWizardMixin
from ui.pages.hardware_browse_mixin import _HardwareBrowseMixin
from ui import styles as _s
from ui.dialog_utils import run_dialog


class HardwareIntegrationPage(QWidget, _HardwareBrowseMixin, _PluginWizardMixin):
    """Hardware Hub — live status dashboard for all imported hardware plugins."""

    # data dict has "_path" embedded so dashboard knows which plugin
    plugin_result     = pyqtSignal(dict)
    # Signal Quality Phase 4 (C4) — one per poll outcome, both directions:
    # (instance_id, unreachable, label, reason). Drives INFRA_UNREACHABLE's
    # EvidenceGate, which needs the healthy observations too in order to end an
    # episode; without them a recovered device would stay "down" forever.
    plugin_reachability = pyqtSignal(str, bool, str, str)
    plugin_failed     = pyqtSignal(str, str)   # (script_path, what to show) — a check that gave no result
    plugin_page_added = pyqtSignal(str, str)   # (script_path, display_label)
    plugin_page_removed = pyqtSignal(str)      # script_path
    plugin_renamed    = pyqtSignal(str, str, str)  # (path, old_label, new_label)
    navigate_to       = pyqtSignal(str)
    geo_map_ip        = pyqtSignal(str)
    port_scan_ip      = pyqtSignal(str)
    check_abuse_ip    = pyqtSignal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._poll_workers: Dict[str, PluginPollingWorker] = {}
        self._cards:   Dict[str, HubCard] = {}
        self._tabs: Optional[QTabWidget] = None
        self._suggested_tab_idx: int = 1
        self._suggested_lay: Optional[QVBoxLayout] = None

        self._build_ui()

        # Started on show, not here: this page is constructed eagerly by the lazy
        # chunk-builder, so a timer started in __init__ ticks all session on a page
        # the user may never open (RULE-WIN18).
        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(30_000)
        self._tick_timer.timeout.connect(self._tick_timestamps)

        self._file_watcher = QFileSystemWatcher(self)
        self._file_watcher.fileChanged.connect(self._on_plugin_file_changed)

        self._start_all_poll_workers()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._tick_timer.isActive():
            self._tick_timer.start()

    def hideEvent(self, event) -> None:
        self._tick_timer.stop()
        super().hideEvent(event)

    # ── UI construction ───────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 8)
        root.setSpacing(8)

        hdr_row = QHBoxLayout()
        title = QLabel("Hardware")
        title.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
        _s.themed_ss(title, "color:{TEXT_PRIMARY};")
        hdr_row.addWidget(title)
        hdr_row.addStretch()
        self._btn_new_plugin = _btn("⬡  New Plugin")
        self._btn_new_plugin.setToolTip(_s.safe_tooltip(
            "Launch the wizard to create a new plugin script from a template"
        ))
        self._btn_new_plugin.clicked.connect(self._on_create_plugin)
        hdr_row.addWidget(self._btn_new_plugin)

        self._btn_add = _btn("＋  Add Integration", accent=True)
        self._btn_add.clicked.connect(self._on_browse)
        hdr_row.addWidget(self._btn_add)

        self._btn_nspkg = _btn("⬡  Import .nspkg")
        self._btn_nspkg.setToolTip(_s.safe_tooltip("Import a .nspkg plugin bundle (ZIP containing plugin.py + manifest.json)"))
        self._btn_nspkg.clicked.connect(self._on_import_nspkg)
        hdr_row.addWidget(self._btn_nspkg)

        root.addLayout(hdr_row)

        self._status_lbl = QLabel("")
        _s.themed_ss(self._status_lbl, "font-size:10px; color:{TEXT_MUTED};")
        root.addWidget(self._status_lbl)

        self._tabs = QTabWidget()
        _s.themed_ss(self._tabs, "QTabWidget::pane {{ border:1px solid {BORDER}; border-radius:4px; }}"
            "QTabBar::tab {{ background:{BG_CARD}; color:{TEXT_MUTED};"
            " padding:5px 14px; border:none; border-bottom:2px solid transparent; }}"
            "QTabBar::tab:selected {{ color:{TEXT_PRIMARY};"
            " border-bottom:2px solid {ACCENT}; }}"
            "QTabBar::tab:hover {{ color:{TEXT_PRIMARY}; }}")
        root.addWidget(self._tabs, 1)

        # ── Tab 0: Hardware (HubCards) ────────────────────────────────────────
        hub_tab = QWidget()
        _s.themed_ss(hub_tab, "background:{BG_DARK};")
        hub_tab_lay = QVBoxLayout(hub_tab)
        hub_tab_lay.setContentsMargins(0, 6, 0, 0)
        hub_tab_lay.setSpacing(6)

        sub = QLabel(
            "Live status for all integrated hardware. "
            "Modems are asked every 30 s, routers and access points every minute, switches every 5 min. "
            "Click ● to expand the signal / topology detail panel."
        )
        sub.setWordWrap(True)
        _s.themed_ss(sub, "color:{TEXT_SECONDARY}; font-size:10px; padding:0 8px;")
        hub_tab_lay.addWidget(sub)

        self._hub_scroll = QScrollArea()
        self._hub_scroll.setWidgetResizable(True)
        self._hub_scroll.setStyleSheet("QScrollArea { border: none; }")
        self._hub_body = QWidget()
        _s.themed_ss(self._hub_body, "background:{BG_DARK};")
        self._hub_lay = QVBoxLayout(self._hub_body)
        self._hub_lay.setContentsMargins(0, 4, 0, 4)
        self._hub_lay.setSpacing(8)
        self._rebuild_hub()
        self._hub_scroll.setWidget(self._hub_body)
        hub_tab_lay.addWidget(self._hub_scroll, 1)

        self._tabs.addTab(hub_tab, "Hardware")

        # ── Tab 1: Suggested — hidden until hw_detect finds matches ───────────
        suggested_tab = QWidget()
        _s.themed_ss(suggested_tab, "background:{BG_DARK};")
        suggested_outer = QVBoxLayout(suggested_tab)
        suggested_outer.setContentsMargins(0, 0, 0, 0)
        suggested_outer.setSpacing(0)

        sug_hdr = QFrame()
        sug_hdr.setObjectName("hubSugHdr")
        _s.themed_ss(sug_hdr, "QFrame#hubSugHdr {{ background:{BG_CARD}; border:none;"
            " border-bottom:1px solid {BORDER}; }}")
        sug_hdr_lay = QHBoxLayout(sug_hdr)
        sug_hdr_lay.setContentsMargins(12, 7, 10, 7)
        sug_title = QLabel("Suggested for your network")
        sug_title.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        _s.themed_ss(sug_title, "color:{AMBER}; border:none; background:transparent;")
        sug_hdr_lay.addWidget(sug_title)
        sug_hdr_lay.addStretch()
        suggested_outer.addWidget(sug_hdr)

        sug_scroll = QScrollArea()
        sug_scroll.setWidgetResizable(True)
        sug_scroll.setStyleSheet("QScrollArea { border: none; }")
        sug_inner = QWidget()
        _s.themed_ss(sug_inner, "background:{BG_DARK};")
        self._suggested_lay = QVBoxLayout(sug_inner)
        self._suggested_lay.setContentsMargins(0, 2, 0, 6)
        self._suggested_lay.setSpacing(0)
        sug_scroll.setWidget(sug_inner)
        suggested_outer.addWidget(sug_scroll)

        self._suggested_tab_idx = self._tabs.addTab(suggested_tab, "Suggested")
        self._tabs.setTabVisible(self._suggested_tab_idx, False)

        # ── Tab 2: Browse community plugins (P3-4) ────────────────────────────
        self._browse_tab_idx = self._tabs.addTab(self._build_browse_tab(), "Browse")

        # ── Tab 3: Write a Plugin guide ───────────────────────────────────────
        self._tabs.addTab(PluginGuide(), "Write a Plugin")

    # ── Hub management ────────────────────────────────────────────────────────

    @staticmethod
    def _bundled_plugins_dir() -> Path:
        return Path(__file__).parent.parent.parent / "plugins"

    def _rebuild_hub(self) -> None:
        while self._hub_lay.count():
            item = self._hub_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._cards.clear()

        self._rebuild_catalog()

        instances = _load_instances()

        if not instances:
            empty = QLabel(
                "No hardware imported yet.\n"
                "Click  ＋ Add Integration  to import a script."
            )
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            _s.themed_ss(empty, "color:{TEXT_MUTED}; font-size:11px; padding:24px 0;")
            self._hub_lay.addWidget(empty)
        else:
            for inst in instances:
                path = inst["path"]
                ok, _, meta = _validate_script(path)
                if not ok:
                    meta = {"name": Path(path).stem, "type": "unknown", "ip": ""}
                last_result = _load_last_result(inst["id"])
                card = HubCard(
                    path, meta, last_result,
                    instance_id=inst["id"],
                    display_name=inst.get("name", ""),
                    instance_ip=inst.get("ip", ""),
                    parent=self._hub_body,
                )
                card.refresh_clicked.connect(self._run_plugin)
                card.remove_clicked.connect(self._remove_plugin)
                card.stop_clicked.connect(self._stop_poll_worker)
                card.reenable_clicked.connect(self._on_reenable_plugin)
                card.install_completed.connect(self._on_install_completed)
                card.add_another.connect(self._on_add_another_instance)
                card.update_credentials_clicked.connect(self._on_update_credentials)
                card.reimport_clicked.connect(self._on_reimport_plugin)
                card.rename_requested.connect(self._on_rename_card)
                self._hub_lay.addWidget(card)
                self._cards[inst["id"]] = card

        self._hub_lay.addStretch()

    def _register_plugin(self, path: str, source: str = "browse") -> None:
        """Unified plugin registration pipeline — all entry points call this.

        Steps (always in this order, regardless of source):
        1. Validate script
        2. Check and install PYPI deps
        3. Copy to AppData stable path
        4. Show credential dialog → live test → capture confirmed IP
        5. Write instance registry entry using confirmed IP
        6. Rebuild hub card
        7. Start poll worker
        8. Emit plugin_page_added → nav updates
        """
        if getattr(self, '_register_active', False):
            return
        self._register_active = True
        try:
            ok, msg, meta = _validate_script(path)
            if not ok:
                self._set_status(f"Validation failed: {msg}", error=True)
                return

            pypi_pkg = meta.get("pypi_package", "")
            if pypi_pkg:
                import importlib.util
                module_name = pypi_pkg.replace("-", "_")
                if importlib.util.find_spec(module_name) is None:
                    if not can_add_libraries():
                        self._set_status(missing_library_text(pypi_pkg), error=True, seconds=30)
                        return
                    dlg = PipInstallDialog(pypi_pkg, parent=self)
                    if run_dialog(dlg) != QDialog.DialogCode.Accepted:
                        self._set_status("Dependency install cancelled.", error=True)
                        return
                    import importlib
                    importlib.invalidate_caches()
                    if importlib.util.find_spec(module_name) is None:
                        self._set_status(
                            f"'{pypi_pkg}' still not importable — check pip output.",
                            error=True,
                        )
                        return

            import shutil as _shutil
            from modules.utils import get_app_data_dir as _gad
            try:
                _dest_dir = _gad() / "plugins"
                _dest_dir.mkdir(parents=True, exist_ok=True)
                _dest = _dest_dir / Path(path).name
                if Path(path).resolve() != _dest.resolve():
                    _shutil.copy2(path, _dest)
                path = str(_dest)
            except Exception as _exc:
                self._set_status(worker_error_text(WE.PLUGIN_REGISTER), error=True)  # colour + auto-clear
                show_worker_error(self._status_lbl, _exc, WE.PLUGIN_REGISTER)
                return

            cred_label = meta.get("credential_label", "")
            hw_ip      = meta.get("ip", "")

            # Check whether this is a truly new registration so we know whether to
            # force the credential dialog (always shown for new instances regardless
            # of any existing keyring entry — e.g. after a settings reset the
            # keyring is not cleared, so silently skipping the dialog would leave
            # the user with no feedback that credentials are being used).
            instances_pre = _load_instances()
            inst_id_pre   = _instance_id(path, hw_ip or path)
            is_new_pre    = not any(i["id"] == inst_id_pre for i in instances_pre)

            if cred_label and hw_ip:
                if is_new_pre:
                    # New registration — always show the dialog even if keyring has
                    # a leftover credential from a previous install or settings reset.
                    accepted, confirmed_ip = show_credential_dialog(
                        self, meta.get("name", Path(path).stem), hw_ip, cred_label,
                        plugin_path=path,
                    )
                    if not accepted:
                        self._set_status("Setup cancelled.", error=True)
                        return
                    hw_ip = confirmed_ip or hw_ip
                else:
                    # Re-registering an existing instance — only prompt if keyring
                    # has no password (user deleted it manually).
                    try:
                        import keyring as _kr
                        existing_pw = _kr.get_password("NetSentinel/hardware", hw_ip)
                    except Exception:
                        existing_pw = None  # non-fatal — treat as no credential
                    if not existing_pw:
                        accepted, confirmed_ip = show_credential_dialog(
                            self, meta.get("name", Path(path).stem), hw_ip, cred_label,
                            plugin_path=path,
                        )
                        if not accepted:
                            self._set_status("Setup cancelled.", error=True)
                            return
                        hw_ip = confirmed_ip or hw_ip

            label   = meta.get("name", Path(path).stem)
            inst_ip = hw_ip
            instances = _load_instances()
            inst_id = _instance_id(path, inst_ip or path)
            is_new  = not any(i["id"] == inst_id for i in instances)
            if is_new:
                instances.append({"id": inst_id, "path": path, "ip": inst_ip, "name": label})
                _save_instances(instances)

            self._set_status(f"Imported '{label}' — running first check…", error=False)
            self._rebuild_hub()
            self._start_poll_worker_inst(inst_id)
            if is_new:
                self.plugin_page_added.emit(path, label)
        finally:
            self._register_active = False

    def _import_bundled(self, path: str) -> None:
        self._register_plugin(path, source="bundled")

    def _start_all_poll_workers(self) -> None:
        self._migrate_stale_paths()
        # An upgrade that ships an updated bundled plugin leaves the deployed
        # AppData copy stale, so verify_signature() reports a hash mismatch and
        # _start_poll_worker_inst() refuses to build the worker — that device
        # then stops being polled entirely, with no surface outside its card.
        # Repair before any worker starts, so the restored file is what gets run.
        try:
            restored = refresh_stale_bundled_plugins(self._bundled_plugins_dir())
            if restored:
                self._set_status(
                    "Updated " + ", ".join(restored) + " to this version "
                    "(the previous copy was kept as .stale.bak).",
                    error=False,
                )
        except Exception:
            pass  # non-fatal — a failed repair must not stop workers starting
        for i, inst in enumerate(_load_instances()):
            inst_id = inst["id"]
            _t1 = QTimer(self)
            _t1.setSingleShot(True)
            _t1.timeout.connect(lambda iid=inst_id: self._smoke_check_deps_inst(iid))
            _t1.start(100)
            _t2 = QTimer(self)
            _t2.setSingleShot(True)
            _t2.timeout.connect(lambda iid=inst_id: self._start_poll_worker_inst(iid, at_start=True))
            _t2.start(i * 3000)

    def _smoke_check_deps(self, path: str) -> None:
        ok, _, meta = _validate_script(path)
        if not ok:
            return
        pypi_pkg = meta.get("pypi_package", "")
        if not pypi_pkg:
            return
        import importlib.util
        module_name = pypi_pkg.replace("-", "_")
        if importlib.util.find_spec(module_name) is not None:
            return
        err_msg = f"DEPS: {pypi_pkg} not installed. Run: pip install {pypi_pkg}"
        for inst_id, card in self._cards.items():
            if card._path == path:
                card.set_error(_classify_error(err_msg))

    def _smoke_check_deps_inst(self, instance_id: str) -> None:
        inst = next((i for i in _load_instances() if i["id"] == instance_id), None)
        if inst:
            self._smoke_check_deps(inst["path"])

    def _migrate_stale_paths(self) -> None:
        _migrate_stale_paths()

    def _start_poll_worker(self, path: str) -> None:
        for inst in _load_instances():
            if inst["path"] == path:
                self._start_poll_worker_inst(inst["id"])
                return

    def ask_routers_again(self) -> None:
        """After a network scan: the names of what it found. Modems have none to give."""
        for worker in self._poll_workers.values():
            if worker._hw_type != "modem" and worker.isRunning():
                worker.trigger_now(by_user=False)

    def _start_poll_worker_inst(self, instance_id: str, at_start: bool = False) -> None:
        if instance_id in self._poll_workers:
            return
        inst = next((i for i in _load_instances() if i["id"] == instance_id), None)
        if inst is None:
            return
        path = inst["path"]

        try:
            from modules.plugin_tools import verify_signature as _vsig
            _signed, _sig_msg = _vsig(path)
            if "MISMATCH" in _sig_msg:
                card = self._cards.get(instance_id)
                if card:
                    card.set_error(
                        "ERR: Plugin hash mismatch — possible tampering. "
                        "Re-import the original plugin or reinstall NetSentinel."
                    )
                return
        except Exception:
            pass  # non-fatal

        ok, _, meta = _validate_script(path)
        hw_type = meta.get("type", "other") if ok else "other"
        saved_config = _load_instance_config(instance_id)
        worker = PluginPollingWorker(
            path=path, hw_type=hw_type,
            instance_id=instance_id,
            instance_ip=inst.get("ip", ""),
            instance_user=_load_user(instance_id),
            config=saved_config or None,
            parent=self,
        )
        worker.setObjectName(inst.get("name", ""))   # names the device in the shutdown log
        cached = _load_last_result(instance_id)
        if at_start and cached:                      # a refused password is not new because the app is
            worker.hold(((cached.get("status") or {}).get("extra") or {}).get("try_again_after"))
        worker.result.connect(
            lambda data, iid=instance_id: self._on_plugin_result(iid, data),
            Qt.ConnectionType.QueuedConnection,
        )
        worker.error.connect(
            lambda msg, iid=instance_id: self._on_plugin_error(iid, msg),
            Qt.ConnectionType.QueuedConnection,
        )
        card = self._cards.get(instance_id)
        if card is not None:
            worker.log_line.connect(
                lambda line, c=card: c.append_log(line),
                Qt.ConnectionType.QueuedConnection,
            )
        # What the last run saw, so that no page is empty until the first answer. Through the worker's
        # own signal, before it starts: so it is always handled before that answer. A timer did this,
        # and in a busy window it came after it: the old result replaced the new one and was saved.
        if cached:
            worker.result.emit({**cached, "_from_last_run": True})
        worker.start()
        self._poll_workers[instance_id] = worker
        if Path(path).exists() and path not in self._file_watcher.files():
            self._file_watcher.addPath(path)

    def closedown(self) -> None:
        for w in list(self._poll_workers.values()):
            self._end_worker(w)
        self._poll_workers.clear()

    @staticmethod
    def _end_worker(worker: PluginPollingWorker) -> None:
        """Stop it. One that still waits for its router outlives the page, or deleting the page ends the app."""
        worker.stop()
        if not worker.wait(2000):
            let_go(worker)

    def _stop_poll_worker(self, path_or_id: str) -> None:
        worker = self._poll_workers.pop(path_or_id, None)
        if worker is None:
            for iid, w in list(self._poll_workers.items()):
                if getattr(w, "_path", "") == path_or_id:
                    self._poll_workers.pop(iid, None)
                    worker = w
                    break
        if worker:
            self._end_worker(worker)

    @pyqtSlot(str)
    def _on_reimport_plugin(self, path: str) -> None:
        self._on_browse()

    @pyqtSlot(str)
    def _on_add_another_instance(self, path: str) -> None:
        ok, _, meta = _validate_script(path)
        if not ok:
            return
        cred_label = meta.get("credential_label", "Password")
        default_ip = meta.get("ip", "")
        hw_name    = meta.get("name", Path(path).stem)

        accepted, confirmed_ip = show_credential_dialog(
            self, f"{hw_name} (new instance)", default_ip, cred_label, plugin_path=path
        )
        if not accepted:
            return

        inst_ip = confirmed_ip or default_ip
        instances = _load_instances()
        existing_names = [i["name"] for i in instances if i["path"] == path]
        idx  = len(existing_names) + 1
        name = f"{hw_name} #{idx}"

        inst_id = _instance_id(path, inst_ip)
        new_inst = {"id": inst_id, "path": path, "ip": inst_ip, "name": name}
        instances.append(new_inst)
        _save_instances(instances)
        self._rebuild_hub()
        self._start_poll_worker_inst(inst_id)
        self.plugin_page_added.emit(path, name)

    @pyqtSlot()
    def _tick_timestamps(self) -> None:
        for card in self._cards.values():
            card.tick_timestamp()

    # ── Plugin execution ──────────────────────────────────────────────────────

    @pyqtSlot(str)
    def _run_plugin(self, path: str) -> None:
        # Workers are stored by instance_id, not path — resolve it first so
        # trigger_now() actually reaches the running worker.
        inst_id = None
        for inst in _load_instances():
            if inst["path"] == path:
                inst_id = inst["id"]
                break

        card = self._cards.get(inst_id) or self._cards.get(path)
        if card:
            card.set_refreshing(True)

        worker = (self._poll_workers.get(inst_id)
                  if inst_id else self._poll_workers.get(path))
        if worker and worker.isRunning():
            worker.trigger_now()
        else:
            self._start_poll_worker(path)

    def _on_plugin_result(self, instance_id: str, data: dict) -> None:
        data["_instance_id"] = instance_id
        inst = next((i for i in _load_instances() if i["id"] == instance_id), None)
        path = inst["path"] if inst else instance_id
        data["_path"] = path
        if data.get("_from_last_run"):
            self.plugin_result.emit(data)       # no check of today, and the card has it already
            return
        ts = time.time()
        data["_ts"] = ts
        _save_last_result(instance_id, data)
        err_in_data = (data.get("status") or {}).get("extra", {}).get("error", "")
        if err_in_data:
            h = _record_error(instance_id, err_in_data)
            self._emit_reachability(instance_id, not err_in_data.startswith("AUTH:"), err_in_data)
            if h.get("disabled"):
                self._stop_poll_worker(instance_id)
        else:
            _record_success(instance_id)
            self._emit_reachability(instance_id, False, "")
        card = self._cards.get(instance_id)
        if card:
            card.update_result(data, ts)
            card.refresh_health_ui()
        self.plugin_result.emit(data)

    def _emit_reachability(self, instance_id: str, unreachable: bool, reason: str) -> None:
        """Report one poll outcome for INFRA_UNREACHABLE evaluation."""
        if reason.startswith(("FILE:", "DEPS:", "ERR:")):
            # The plugin itself is broken (file moved, library missing), or the
            # device answered something else than asked: that says nothing about
            # whether it is there — not an observation.
            return
        # The instance's own name ("ZTE MC889"). Cards carry no label attribute,
        # so the old card lookup always fell back to the opaque instance id.
        inst = next((i for i in _load_instances() if i.get("id") == instance_id), None)
        label = (inst or {}).get("name") or (inst or {}).get("label") or ""
        self.plugin_reachability.emit(
            instance_id, unreachable, label or instance_id, reason,
        )

    def _instance_id_for_path(self, path: str) -> "str | None":
        for iid, card in self._cards.items():
            if card._path == path:
                return iid
        return None

    @pyqtSlot(str)
    def _on_plugin_file_changed(self, path: str) -> None:
        """P6-4: QFileSystemWatcher callback — plugin file modified or deleted."""
        if Path(path).exists():
            if path not in self._file_watcher.files():
                self._file_watcher.addPath(path)
            for iid, worker in self._poll_workers.items():
                if getattr(worker, "_path", "") == path and worker.isRunning():
                    worker.trigger_now()
                    break
        else:
            inst_id = self._instance_id_for_path(path)
            if inst_id:
                self._on_plugin_error(inst_id, f"FILE: plugin file not found at {path}")

    def _on_plugin_error(self, instance_id: str, msg: str) -> None:
        h = _record_error(instance_id, msg)
        # An AUTH failure means the device answered and rejected us — that is a
        # credentials problem, not an unreachable one. Mirrors _record_error()'s
        # own carve-out; without it a mistyped password would raise "your modem
        # is not responding".
        self._emit_reachability(instance_id, not msg.startswith("AUTH:"), msg)
        card = self._cards.get(instance_id)
        text = plugin_error_text(msg)
        inst = next((i for i in _load_instances() if i.get("id") == instance_id), None)
        if inst:
            shown = worker_error_text(WE.PLUGIN_ERROR) if text is None else text
            if h.get("disabled"):
                shown += " The checks have stopped: click Re-enable on the Hardware page."
            self.plugin_failed.emit(inst.get("path", ""), shown)
        if card:
            if text is None:
                card.set_error("", raw=msg)  # unrecognised: fixed text, msg as detail (RULE-A2)
            else:
                card.set_error(text)
            card.refresh_health_ui()
            if h.get("disabled"):
                self._stop_poll_worker(instance_id)
                card.mark_disabled()

    # ── Health / re-enable / reload ───────────────────────────────────────────

    @pyqtSlot(str)
    def _on_reenable_plugin(self, path: str) -> None:
        self._start_poll_worker(path)

    @pyqtSlot(str)
    def _on_install_completed(self, path: str) -> None:
        import importlib
        importlib.invalidate_caches()
        self._stop_poll_worker(path)
        _reset_health(path)
        card = self._cards.get(path)
        if card:
            card._btn_install.setVisible(False)
            card._btn_reenable.setVisible(False)
            _s.themed_ss(card._dot, "color:{TEXT_MUTED}; font-size:13px; border:none; background:transparent;")
            card._metrics_lbl.setText("Library installed — reconnecting…")
        _t = QTimer(self)
        _t.setSingleShot(True)
        _t.timeout.connect(lambda p=path: self._start_poll_worker(p))
        _t.start(300)

    @pyqtSlot(str)
    def _on_update_credentials(self, instance_id: str) -> None:
        """P4-1: Re-open credential dialog for an AUTH-error card."""
        inst = next((i for i in _load_instances() if i["id"] == instance_id), None)
        if inst is None:
            return
        path = inst["path"]
        ok, _, meta = _validate_script(path)
        if not ok:
            return
        cred_label = meta.get("credential_label", "Password")
        hw_name    = inst.get("name") or meta.get("name", Path(path).stem)
        current_ip = inst.get("ip") or meta.get("ip", "")

        accepted, confirmed_ip = show_credential_dialog(
            self, hw_name, current_ip, cred_label, plugin_path=path
        )
        if not accepted:
            return

        if confirmed_ip and confirmed_ip != current_ip:
            instances = _load_instances()
            for i in instances:
                if i["id"] == instance_id:
                    i["ip"] = confirmed_ip
            _save_instances(instances)

        _adopt_credentials(instance_id, _instance_id(path, confirmed_ip or current_ip))
        _reset_health(instance_id)
        self._stop_poll_worker(instance_id)
        card = self._cards.get(instance_id)
        if card:
            card._btn_update_cred.setVisible(False)
            card._btn_reenable.setVisible(False)
            _s.themed_ss(card._dot, "color:{TEXT_MUTED}; font-size:13px; border:none; background:transparent;")
            card._metrics_lbl.setText("Credentials updated — reconnecting…")
        _t = QTimer(self)
        _t.setSingleShot(True)
        _t.timeout.connect(lambda iid=instance_id: self._start_poll_worker_inst(iid))
        _t.start(300)

    @pyqtSlot(str, str, str)
    def _on_rename_card(self, instance_id: str, old_name: str, new_name: str) -> None:
        instances = _load_instances()
        path = ""
        for inst in instances:
            if inst["id"] == instance_id:
                inst["name"] = new_name
                path = inst.get("path", "")
                break
        if path:
            _save_instances(instances)
            self.plugin_renamed.emit(path, old_name, new_name)

    # ── Import / remove ───────────────────────────────────────────────────────

    def _on_import_nspkg(self) -> None:
        """Import a .nspkg plugin bundle (P3-5)."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Import plugin bundle", "",
            "NetSentinel plugin bundles (*.nspkg);;ZIP files (*.zip)",
            options=QFileDialog.Option.DontUseNativeDialog,
        )
        if not path:
            return

        try:
            from modules.nspkg import unpack_nspkg
            from modules.utils import get_app_data_dir
            dest_dir = get_app_data_dir() / "plugins"
            plugin_path, manifest = unpack_nspkg(path, dest_dir)
        except Exception as exc:
            # unpack_nspkg's ValueError names the exact rule broken; it goes in the detail.
            self._set_status(worker_error_text(WE.PLUGIN_BUNDLE_IMPORT), error=True)  # colour + auto-clear
            show_worker_error(self._status_lbl, exc, WE.PLUGIN_BUNDLE_IMPORT)
            return

        if not _is_consented(str(plugin_path)):
            if not show_unsigned_warning(self, str(plugin_path)):
                return
            _record_consent(str(plugin_path))

        ok, msg, meta = _validate_script(str(plugin_path))
        if not ok:
            self._set_status(f"Bundle plugin invalid: {msg}", error=True)
            return

        name = manifest.get("name") or meta.get("name", plugin_path.stem)
        self._set_status(f"Importing '{name}' from bundle…", error=False)
        self._import_bundled(str(plugin_path))

    def _on_browse(self) -> None:
        if getattr(self, '_browse_active', False):
            return
        self._browse_active = True
        try:
            path, _ = QFileDialog.getOpenFileName(
                self, "Select hardware integration script", "",
                "Python files (*.py)",
                options=QFileDialog.Option.DontUseNativeDialog,
            )
        finally:
            self._browse_active = False
        if not path:
            return

        bundled_dir = self._bundled_plugins_dir()
        is_bundled = Path(path).resolve().parent == bundled_dir.resolve()
        if not is_bundled and not _is_consented(path):
            if not show_unsigned_warning(self, path):
                return
            _record_consent(path)

        self._register_plugin(path, source="browse")

    @pyqtSlot(str)
    def _remove_plugin(self, path_or_id: str) -> None:
        self._stop_poll_worker(path_or_id)
        instances = _load_instances()
        remaining = [i for i in instances if i["id"] != path_or_id]
        if len(remaining) == len(instances):
            removed = next((i for i in instances if i["path"] == path_or_id), None)
            if removed:
                remaining = [i for i in instances if i["id"] != removed["id"]]
                path_or_id = removed["path"]
        _save_instances(remaining)
        for gone in (i for i in instances if i not in remaining):
            shared = any(i.get("ip") == gone.get("ip") for i in remaining)
            forget_password(gone["id"], "" if shared else gone.get("ip", ""))
        self._set_status(f"Removed {Path(path_or_id).name}.", error=False)
        self._rebuild_hub()
        self.plugin_page_removed.emit(path_or_id)

    # ── Status helper ─────────────────────────────────────────────────────────

    def _set_status(self, text: str, error: bool = False, seconds: int = 5) -> None:
        color_name = "AMBER" if error else "GREEN"
        self._status_lbl.setText(text)
        _s.themed_ss(self._status_lbl, lambda cn=color_name: f"font-size:10px; color:{getattr(_s, cn)};")
        _t = QTimer(self)
        _t.setSingleShot(True)
        _t.timeout.connect(lambda: self._status_lbl.setText(""))
        _t.start(seconds * 1000)
