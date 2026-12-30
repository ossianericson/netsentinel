"""
tabs_analysis_isp.py — _AnalysisIspMixin: ISP Accountability Report export,
email complaint copy, and forum (Reddit) post copy for the Network Grade page.

Extracted from ui/tabs_analysis.py to keep that file within its LOC budget
(RULE-AH1). Dashboard inherits _AnalysisIspMixin via TabBuilderMixin.

Requires the host Dashboard to provide: self._m1_result, self._diag_result,
self._bm_stack, self._bm_verdict_label, self._pending_isp_report,
self._logger_worker, self._last_benchmark_result, self._store (Speed Test history,
the only source of the download speed quoted), and self._start_diagnostics().
"""
from __future__ import annotations

import datetime
import logging
import time
import webbrowser
from pathlib import Path

from PyQt6.QtCore import pyqtSlot
from PyQt6.QtWidgets import QFileDialog

from modules.traceroute_parse import hop_loss_rows
from modules.app_paths import user_folder
from ui import styles as _s
from ui import worker_error_catalogue as WE
from ui.app_settings import get_plan_speed_mbps
from ui.dialog_utils import run_dialog
from ui.error_display import show_error_dialog
# A test address this network blocks is not an ISP outage (R2 deviation d).
from workers.probe_check_worker import probe_reachability_hint_on


def _whats_wrong_watch(host):
    """The last What's Wrong? connection watch as (result, start ts); (None, None) if none ran.

    A module function, not a mixin method: the handlers below are also called
    unbound on stand-in hosts that do not inherit the mixin.
    """
    page = getattr(host, "_diagnosis_page", None)
    evidence = page.last_watch_evidence() if page is not None else None
    return evidence if evidence is not None else (None, None)


def _speed_test_evidence(host):
    """(newest successful Speed Test of the last 7 days, per-server medians of the last 30
    days) from Speed Test history; (None, []) when there is no store or it fails.

    Step 3a of the product-surface audit: the report and complaint go to the ISP, so they
    quote a real Speed Test, never the Health Check's 2 MB probe (diag_result), which reads
    ~60 Mbps on a ~490 Mbps line. A module function, like _whats_wrong_watch."""
    store = getattr(host, "_store", None)
    if store is None:
        return None, []
    from modules.speed_drop_detector import latest_download_evidence, server_medians
    try:
        history = store.query_speed_test_history(hours=30 * 24.0, limit=400)
    except Exception:
        logging.getLogger(__name__).debug("speed history unavailable for the ISP report",
                                          exc_info=True)
        return None, []   # the report then says download speed was not measured
    now = time.time()
    return latest_download_evidence(history, now), server_medians(history, now, days=30.0)


class _AnalysisIspMixin:
    """ISP report / complaint / forum-post handlers for the benchmark tab."""

    @pyqtSlot()
    def _export_isp_report(self):
        if self._m1_result is None and getattr(self, "_diag_result", None) is None:
            self._bm_stack.setCurrentIndex(1)
            self._bm_verdict_label.setText("Running diagnostics to build the ISP report…")
            self._pending_isp_report = True
            self._start_diagnostics()
            return

        try:
            from modules.report_exporter import save_isp_report
            from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLineEdit as _QLE

            # Collect optional ISP name & account ref from user
            dlg = QDialog(self)
            dlg.setWindowTitle("Network Health Report — Optional Details")
            dlg.setMinimumWidth(380)
            _s.themed_ss(dlg, "background:{BG_DARK}; color:{TEXT_PRIMARY};")
            form = QFormLayout(dlg)
            isp_edit = _QLE()
            isp_edit.setPlaceholderText("e.g. BT, Virgin Media, Comcast…")
            _s.themed_ss(isp_edit, "background:{BG_CARD}; color:{TEXT_PRIMARY}; border:1px solid {BORDER}; border-radius:4px; padding:4px;")
            ref_edit = _QLE()
            ref_edit.setPlaceholderText("e.g. REF-123456 (optional)")
            _s.themed_ss(ref_edit, "background:{BG_CARD}; color:{TEXT_PRIMARY}; border:1px solid {BORDER}; border-radius:4px; padding:4px;")
            form.addRow("ISP Name:", isp_edit)
            form.addRow("Account / Ticket Ref:", ref_edit)
            btns = QDialogButtonBox(
                QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
            )
            btns.accepted.connect(dlg.accept)
            btns.rejected.connect(dlg.reject)
            form.addRow(btns)
            if run_dialog(dlg) != QDialog.DialogCode.Accepted:
                return

            isp_name   = isp_edit.text().strip()
            account_ref = ref_edit.text().strip()

            # Gather data
            log_summary = None
            if self._logger_worker:
                try:
                    log_summary = self._logger_worker.get_summary()
                except Exception:
                    pass  # non-fatal — logger worker may be unavailable
            bm_result = getattr(self, "_last_benchmark_result", None)

            # Pick save path
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            default_name = f"ISP_Report_{ts}.html"
            docs_dir = user_folder("Documents") / "NetSentinel" / "reports"
            docs_dir.mkdir(parents=True, exist_ok=True)
            path_str, _ = QFileDialog.getSaveFileName(
                self, "Save Network Health Report", str(docs_dir / default_name),
                "HTML Report (*.html);;All Files (*)",
                options=QFileDialog.Option.DontUseNativeDialog,
            )
            if not path_str:
                return

            watch, watch_ts = _whats_wrong_watch(self)
            speed_ev, speed_medians = _speed_test_evidence(self)
            out = save_isp_report(
                output_path=Path(path_str),
                log_summary=log_summary,
                diag_result=self._diag_result,
                mtr_result=hop_loss_rows(getattr(self, "_mtr_stats", None) or {}),
                benchmark_result=bm_result,
                m1_result=self._m1_result,
                public_ip=getattr(self._diag_result, "public_ip", "") or "",
                isp_name=isp_name,
                account_ref=account_ref,
                connection_watch=watch,
                watch_ts=watch_ts,
                download_evidence=speed_ev,
                plan_mbps=get_plan_speed_mbps(),
                speed_medians=speed_medians,
                reachability_hint=probe_reachability_hint_on(),
            )
            webbrowser.open(out.as_uri())
        except Exception as exc:
            show_error_dialog(self, exc, WE.EXPORT_ISP_REPORT, retry=self._export_isp_report)

    @pyqtSlot()
    def _copy_isp_complaint(self):
        """Copy a ready-to-email ISP complaint script using NetSentinel's own measurements."""
        try:
            from PyQt6.QtWidgets import (
                QCheckBox as _QCB, QDialog, QDialogButtonBox,
                QFormLayout, QLineEdit as _QLE,
            )
            from modules.report_isp import generate_isp_complaint_text

            dlg = QDialog(self)
            dlg.setWindowTitle("Copy ISP Complaint — Details")
            dlg.setMinimumWidth(400)
            _s.themed_ss(dlg, "background:{BG_DARK}; color:{TEXT_PRIMARY};")
            form = QFormLayout(dlg)

            isp_edit = _QLE()
            isp_edit.setPlaceholderText("e.g. BT, Virgin Media, Comcast…")
            _s.themed_ss(isp_edit, "background:{BG_CARD}; color:{TEXT_PRIMARY}; border:1px solid {BORDER};"
                " border-radius:4px; padding:4px;")
            ref_edit = _QLE()
            ref_edit.setPlaceholderText("e.g. REF-123456 (optional)")
            _s.themed_ss(ref_edit, "background:{BG_CARD}; color:{TEXT_PRIMARY}; border:1px solid {BORDER};"
                " border-radius:4px; padding:4px;")
            legal_chk = _QCB("Include UK/EU SLA legal statement (Ofcom / Consumer Rights Act)")
            _s.themed_ss(legal_chk, "color:{TEXT_PRIMARY}; font-size:11px;")

            form.addRow("ISP Name:", isp_edit)
            form.addRow("Account / Ticket Ref:", ref_edit)
            form.addRow("", legal_chk)

            btns = QDialogButtonBox(
                QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
            )
            btns.accepted.connect(dlg.accept)
            btns.rejected.connect(dlg.reject)
            form.addRow(btns)

            if run_dialog(dlg) != QDialog.DialogCode.Accepted:
                return

            log_summary = None
            if self._logger_worker:
                try:
                    log_summary = self._logger_worker.get_summary()
                except Exception:
                    pass  # non-fatal — logger worker may be unavailable
            bm_result = getattr(self, "_last_benchmark_result", None)

            watch, watch_ts = _whats_wrong_watch(self)
            speed_ev, speed_medians = _speed_test_evidence(self)
            text = generate_isp_complaint_text(
                log_summary=log_summary,
                diag_result=getattr(self, "_diag_result", None),
                benchmark_result=bm_result,
                isp_name=isp_edit.text().strip(),
                account_ref=ref_edit.text().strip(),
                include_legal=legal_chk.isChecked(),
                connection_watch=watch,
                watch_ts=watch_ts,
                download_evidence=speed_ev,
                plan_mbps=get_plan_speed_mbps(),
                speed_medians=speed_medians,
                reachability_hint=probe_reachability_hint_on(),
            )
            from PyQt6.QtWidgets import QApplication
            QApplication.clipboard().setText(text)
        except Exception as exc:
            show_error_dialog(self, exc, WE.COPY_ISP_COMPLAINT)
        else:
            from ui.widgets.toast import ToastManager
            ToastManager.show("ISP complaint copied to clipboard", "success")

    @pyqtSlot()
    def _copy_isp_reddit_post(self):
        """Copy a sanitized, forum-ready Markdown post presenting ISP evidence.
        Reuses the same measurements as the complaint email; the public WAN IP
        is never included (modules/forum_export + report_sanitizer)."""
        try:
            from modules.forum_export import build_isp_forum_markdown
            log_summary = None
            if self._logger_worker:
                try:
                    log_summary = self._logger_worker.get_summary()
                except Exception:
                    pass  # non-fatal — logger worker may be unavailable
            speed_ev, _medians = _speed_test_evidence(self)
            md = build_isp_forum_markdown(
                log_summary=log_summary,
                diag_result=getattr(self, "_diag_result", None),
                benchmark_result=getattr(self, "_last_benchmark_result", None),
                download_evidence=speed_ev,
                plan_mbps=get_plan_speed_mbps(),
                reachability_hint=probe_reachability_hint_on(),
            )
            from PyQt6.QtWidgets import QApplication
            QApplication.clipboard().setText(md)
            from ui.widgets.toast import ToastManager
            ToastManager.show("Reddit post copied — sanitized and safe to paste", "success")
        except Exception as exc:
            show_error_dialog(self, exc, WE.COPY_ISP_FORUM_POST)
