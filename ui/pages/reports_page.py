"""
ReportsPage — UI for scheduled auto-report generation (T2#9).

Shows:
  • Schedule configuration (interval, output directory, enable/disable)
  • "Generate Now" button
  • Recent reports list (last N)

Conforms to the NetSentinel enterprise UI design system:
  • Light content area (BG_DARK)
  • Cards with WHITE background, 1px BORDER border, 0px radius
  • Table header TH_BG / white, 11px rows, zebra striping
"""

from __future__ import annotations

import logging
from pathlib import Path

import matplotlib
matplotlib.use("QtAgg")
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from modules.chart_fonts import install as _install_chart_fonts
_install_chart_fonts()   # non-Latin text drew as empty boxes (DejaVu Sans only)

from PyQt6.QtCore    import QSettings, Qt, QUrl, pyqtSlot
from PyQt6.QtGui     import QDesktopServices
from PyQt6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QPushButton, QSizePolicy, QSpinBox,
    QVBoxLayout, QWidget, QCheckBox,
)

from modules.app_paths import user_home
from modules.metric_store      import MetricStore
from ui import styles as _s
from ui import worker_error_catalogue as WE
from ui.error_display import show_error_dialog, show_worker_error
from ui.tabs_helpers import _make_scroll_area
from modules.report_pdf import NoPdfBackendError

_log = logging.getLogger(__name__)


# ── Helpers ───────────────────────────────────────────────────────────────────

def stored_report_config():
    """The schedule as it was applied last, also for the worker that starts before this page.

    In v2.8.0 "Apply Settings" lasted until the app was closed: reports that had been switched
    off were written again after the next start, into the default folder.
    """
    from modules.report_scheduler import ReportConfig
    qs, default = QSettings("NetSentinel", "NetSentinel"), ReportConfig()
    folder = Path(qs.value("reports/output_dir", "", type=str) or default.output_dir)
    return ReportConfig(
        output_dir     = folder if folder.is_absolute() else default.output_dir,
        interval_hours = qs.value("reports/interval_hours", default.interval_hours, type=float),
        enabled        = qs.value("reports/enabled", default.enabled, type=bool),
    )


def _card(title: str) -> tuple[QWidget, QVBoxLayout]:
    """Return a card container + its body layout."""
    outer = QWidget()
    _s.themed_ss(outer, "QWidget {{ background:{BG_CARD}; border:1px solid {BORDER}; border-radius:{CARD_RADIUS}; }}")
    outer_lay = QVBoxLayout(outer)
    outer_lay.setContentsMargins(0, 0, 0, 0)
    outer_lay.setSpacing(0)

    # Title bar
    title_bar = QLabel(title)
    _s.themed_ss(title_bar, "QLabel {{ background:{BG_CARD}; border-bottom:1px solid {CARD_HDR_BORDER};"
        " padding:4px 12px; font-size:13px; font-weight:bold; color:{TEXT_PRIMARY}; }}")
    outer_lay.addWidget(title_bar)

    body = QWidget()
    _s.themed_ss(body, "background:{BG_CARD}; border:none;")
    body_lay = QVBoxLayout(body)
    body_lay.setContentsMargins(12, 10, 12, 10)
    body_lay.setSpacing(8)
    outer_lay.addWidget(body)

    return outer, body_lay


def _kpi_tile(label: str, value: str = "—") -> tuple[QWidget, QLabel]:
    tile = QWidget()
    _s.themed_ss(tile, "QWidget {{ background:{BG_CARD}; border:1px solid {BORDER};"
        " border-left:3px solid {ACCENT}; padding:4px 8px; }}")
    tile.setMinimumWidth(120)
    tile.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    lay = QVBoxLayout(tile)
    lay.setContentsMargins(6, 4, 6, 4)
    lay.setSpacing(2)
    lbl = QLabel(label.upper())
    _s.themed_ss(lbl, "font-size:9px; font-weight:bold; color:{TEXT_SECONDARY}; border:none;")
    val = QLabel(value)
    _s.themed_ss(val, "font-size:22px; font-weight:bold; color:{TEXT_PRIMARY}; border:none;")
    lay.addWidget(lbl)
    lay.addWidget(val)
    return tile, val


# ── Page ──────────────────────────────────────────────────────────────────────

class ReportsPage(QWidget):
    """
    Auto-report schedule configuration and history viewer.
    Receives the ReportSchedulerWorker reference from app.py after the
    page is registered in the dashboard.
    """

    def __init__(self, store: MetricStore, report_worker=None, parent=None):
        super().__init__(parent)
        self._store  = store
        self._worker = report_worker   # may be set later via set_worker()
        self._error_count = 0
        self._setup_ui()

    def set_worker(self, worker) -> None:
        """Inject the worker after construction (called from app.py)."""
        self._worker = worker

    # ── UI ────────────────────────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        _s.themed_ss(self, "QWidget#ReportsPage {{ background:{BG_DARK}; }}")
        self.setObjectName("ReportsPage")

        # Scrolls rather than cutting its bottom off when the page is short (Tips open).
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        inner = QWidget()
        outer.addWidget(_make_scroll_area(inner))
        root = QVBoxLayout(inner)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        # Page title
        from ui.widgets.page_header import PageHeaderBar
        _hdr = PageHeaderBar("Auto-Report Generation", subtitle="Saves a network health report to a folder on a schedule.")
        _hdr.show_first_visit_banner(
            "auto_report",
            "Set a schedule once and a formatted health report — grade, devices, alerts — "
            "is saved to your folder while NetSentinel runs.",
        )
        root.addWidget(_hdr)

        # KPI row
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        tile_total,  self._kpi_total   = _kpi_tile("Reports Generated", "0")
        tile_errors, self._kpi_errors  = _kpi_tile("Errors", "0")
        tile_last,   self._kpi_last    = _kpi_tile("Last Report", "—")
        kpi_row.addWidget(tile_total)
        kpi_row.addWidget(tile_errors)
        kpi_row.addWidget(tile_last)
        kpi_row.addStretch()
        root.addLayout(kpi_row)

        # ── Sparkline preview chart (POLISH-14) ───────────────────────────────
        preview_card, preview_lay = _card("Network Health — Last 7 Days")
        self._preview_fig = Figure(facecolor=_s.CHART_BG, figsize=(6, 1.4), dpi=96)
        self._preview_ax = self._preview_fig.add_subplot(111)
        self._preview_fig.set_tight_layout({"pad": 0.4})  # applied once; avoids per-redraw accumulation
        self._preview_canvas = FigureCanvas(self._preview_fig)
        _s.themed_ss(self._preview_canvas, "background:{CHART_BG}; border:none;")
        self._preview_canvas.setFixedHeight(140)
        self._preview_canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        preview_lay.addWidget(self._preview_canvas)
        self._preview_status = QLabel("Loading…")
        _s.themed_ss(self._preview_status, "font-size:10px; color:{TEXT_MUTED}; background:transparent;")
        self._preview_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview_lay.addWidget(self._preview_status)
        root.addWidget(preview_card)
        self._load_preview_chart()

        # Schedule config card
        cfg_card, cfg_lay = _card("Schedule Configuration")

        # Enable checkbox
        stored = stored_report_config()
        self._chk_enabled = QCheckBox("Enable automatic report generation")
        self._chk_enabled.setChecked(stored.enabled)
        _s.themed_ss(self._chk_enabled, "font-size:11px; color:{TEXT_PRIMARY};")
        cfg_lay.addWidget(self._chk_enabled)

        # Interval row
        int_row = QHBoxLayout()
        int_row.setSpacing(8)
        int_lbl = QLabel("Generate every")
        _s.themed_ss(int_lbl, "font-size:11px; color:{TEXT_PRIMARY};")
        self._spin_hours = QSpinBox()
        self._spin_hours.setRange(1, 8760)
        self._spin_hours.setValue(int(stored.interval_hours))
        self._spin_hours.setFixedWidth(_s.SPINBOX_WIDTH_WIDE_PLAIN)
        # background-color/color/font-size ONLY -- border/padding make the
        # +/- buttons unclickable under windows11 (see style_spinbox() docstring).
        _s.themed_ss(self._spin_hours, "font-size:11px; color:{TEXT_PRIMARY}; background:{BG_CARD};")
        _s.style_spinbox(self._spin_hours)
        int_row.addWidget(int_lbl)
        int_row.addWidget(self._spin_hours)
        int_row.addWidget(QLabel("hours"))
        int_row.addStretch()
        cfg_lay.addLayout(int_row)

        # Output dir row
        dir_row = QHBoxLayout()
        dir_row.setSpacing(8)
        dir_lbl = QLabel("Output directory")
        _s.themed_ss(dir_lbl, "font-size:11px; color:{TEXT_PRIMARY};")
        self._txt_dir = QLineEdit(str(stored.output_dir))
        _s.themed_ss(self._txt_dir, "font-size:11px; color:{TEXT_PRIMARY}; border:1px solid {BORDER}; padding:2px 6px;")
        self._btn_browse = QPushButton("Browse…")
        self._btn_browse.setFixedHeight(26)
        _s.themed_ss(self._btn_browse, "font-size:11px; color:{ACCENT}; border:1px solid {ACCENT};"
            " background:{BG_CARD}; padding:0 10px;")
        self._btn_browse.clicked.connect(self._browse_dir)
        dir_row.addWidget(dir_lbl)
        dir_row.addWidget(self._txt_dir, 1)
        dir_row.addWidget(self._btn_browse)
        cfg_lay.addLayout(dir_row)

        # Apply + Generate Now
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self._btn_apply = QPushButton("Apply Settings")
        self._btn_apply.setFixedHeight(34)
        _s.themed_ss(self._btn_apply, "font-size:12px; font-weight:bold; color:{WHITE}; background:{ACCENT};"
            " border:none; padding:0 18px; border-radius:4px;")
        self._btn_apply.clicked.connect(self._apply_settings)
        self._btn_now = QPushButton("Generate Now")
        self._btn_now.setFixedHeight(34)
        _s.themed_ss(self._btn_now, "font-size:12px; font-weight:bold; color:{ACCENT}; background:{BG_CARD};"
            " border:1px solid {ACCENT}; padding:0 18px; border-radius:4px;")
        self._btn_now.clicked.connect(self._generate_now)
        self._btn_pdf = QPushButton("Export PDF")
        self._btn_pdf.setFixedHeight(34)
        _s.themed_ss(self._btn_pdf, "font-size:12px; font-weight:bold; color:{ACCENT}; background:{BG_CARD};"
            " border:1px solid {ACCENT}; padding:0 18px; border-radius:4px;")
        self._btn_pdf.clicked.connect(self._export_pdf)
        self._btn_copy = QPushButton("Copy Summary")
        self._btn_copy.setFixedHeight(34)
        _s.themed_ss(self._btn_copy, "font-size:12px; color:{TEXT_SECONDARY}; background:transparent;"
            " border:1px solid {BORDER}; padding:0 14px; border-radius:4px;")
        self._btn_copy.clicked.connect(self._copy_summary)
        self._btn_open_folder = QPushButton("Open Folder ›")
        self._btn_open_folder.setFixedHeight(34)
        _s.themed_ss(self._btn_open_folder, "font-size:12px; color:{TEXT_SECONDARY}; background:transparent;"
            " border:1px solid {BORDER}; padding:0 14px; border-radius:4px;")
        self._btn_open_folder.clicked.connect(self._open_output_folder)
        btn_row.addWidget(self._btn_apply)
        btn_row.addWidget(self._btn_now)
        btn_row.addWidget(self._btn_pdf)
        btn_row.addWidget(self._btn_copy)
        btn_row.addWidget(self._btn_open_folder)
        btn_row.addStretch()
        cfg_lay.addLayout(btn_row)

        # Report failures (worker or inline) — RULE-SURF1; cleared by the next saved report.
        self._lbl_status = QLabel("")
        self._lbl_status.setWordWrap(True)
        _s.themed_ss(self._lbl_status, "font-size:11px; color:{TEXT_SECONDARY}; border:none;"
            " background:transparent;")
        cfg_lay.addWidget(self._lbl_status)
        self._lbl_status.setVisible(False)

        root.addWidget(cfg_card)

        # Recent reports card
        hist_card, hist_lay = _card("Recent Reports")
        self._report_list = QListWidget()
        _s.themed_ss(self._report_list, "QListWidget {{ font-size:11px; color:{TEXT_PRIMARY}; border:none;"
            " background:{BG_CARD}; }}"
            "QListWidget::item {{ padding:4px 8px; border-bottom:1px solid {TABLE_ROW_BORDER}; }}"
            "QListWidget::item:hover {{ background:{BG_HOVER}; }}"
            "QListWidget::item:selected {{ background:{TABLE_SEL}; color:{TEXT_PRIMARY}; }}")
        self._report_list.setFixedHeight(220)
        self._report_list.itemDoubleClicked.connect(self._open_report)
        hist_lay.addWidget(self._report_list)
        self._lbl_empty = QLabel("No reports generated yet. Click \"Generate Now\" to create one.")
        _s.themed_ss(self._lbl_empty, "font-size:11px; color:{INPUT_PLACEHOLDER}; padding:8px;")
        self._lbl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hist_lay.addWidget(self._lbl_empty)
        root.addWidget(hist_card)

        root.addStretch()
        self._sync_list_visibility()

    # ── Slots ─────────────────────────────────────────────────────────────────

    @pyqtSlot(str)
    def on_report_saved(self, path: str) -> None:
        """Called when the worker emits report_saved(path)."""
        self._btn_now.setEnabled(True)
        self._btn_now.setText("Generate Now")
        self._show_report_failure(None)
        item = QListWidgetItem(path)
        item.setData(Qt.ItemDataRole.UserRole, path)
        item.setForeground(Qt.GlobalColor.darkGreen if Path(path).exists() else Qt.GlobalColor.gray)
        self._report_list.insertItem(0, item)
        # Update KPI
        count = int(self._kpi_total.text()) + 1 if self._kpi_total.text().isdigit() else 1
        self._kpi_total.setText(str(count))
        ts = Path(path).stem.replace("netsentinel-report-", "")
        self._kpi_last.setText(ts.replace("_", " ") if ts else "now")
        self._sync_list_visibility()

    @pyqtSlot(str)
    def on_worker_error(self, msg: str) -> None:
        self._error_count += 1
        self._kpi_errors.setText(str(self._error_count))
        self._btn_now.setEnabled(True)
        self._btn_now.setText("Generate Now")
        self._show_report_failure(msg)

    def _show_report_failure(self, raw: object) -> None:
        """Show a report failure (raw text stays in the tooltip and log); None clears it."""
        if raw is None:
            self._lbl_status.clear()
            self._lbl_status.setVisible(False)
            return
        show_worker_error(self._lbl_status, raw, WE.SCHEDULED_REPORT)
        self._lbl_status.setVisible(True)

    # ── Preview chart (POLISH-14) ─────────────────────────────────────────────

    def refresh_theme(self) -> None:
        """Live theme switch: re-read the figure facecolor and re-render the
        sparkline preview (canvas background re-applies via themed_ss)."""
        self._preview_fig.set_facecolor(_s.CHART_BG)
        self._load_preview_chart()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._load_preview_chart()   # a grade run since the last visit

    def _load_preview_chart(self) -> None:
        """Network Grade scores over the last 7 days."""
        ax = self._preview_ax
        ax.cla()
        ax.set_facecolor(_s.CHART_PLOT_BG)
        self._preview_fig.set_facecolor(_s.CHART_BG)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        ax.spines["bottom"].set_color(_s.CHART_GRID)
        ax.spines["left"].set_color(_s.CHART_GRID)
        ax.tick_params(colors=_s.TEXT_MUTED, labelsize=8)
        ax.grid(True, color=_s.CHART_GRID, linewidth=0.6, linestyle="-")

        dates, scores = self._query_preview_data()
        if len(scores) >= 2:
            ax.plot(dates, scores, color=_s.GREEN, linewidth=1.5, marker="s", markersize=3)
            ax.set_ylim(0, 100)
            ax.set_ylabel("Network Grade", color=_s.GREEN, fontsize=8)
        else:
            ax.text(0.5, 0.5, "Run Network Grade at least twice in a week to see a trend.",
                    ha="center", va="center", transform=ax.transAxes,
                    color=_s.TEXT_MUTED, fontsize=9)
        self._preview_status.setVisible(False)
        self._preview_canvas.draw()

    def _query_preview_data(self):
        """(dates, scores) of the last 7 days' grades, oldest first."""
        import datetime as _dt
        if self._store is None:
            return [], []
        try:
            rows = self._store.query_grade_history(hours=168.0)
        except Exception:
            _log.debug("grade history unavailable for the report preview", exc_info=True)
            return [], []
        return ([_dt.datetime.fromtimestamp(r["ts"]) for r in rows], [r["score"] for r in rows])

    # ── Actions ───────────────────────────────────────────────────────────────

    def _browse_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(
            self, "Select output directory", self._txt_dir.text(),
            options=QFileDialog.Option.ShowDirsOnly | QFileDialog.Option.DontUseNativeDialog,
        )
        if d:
            self._txt_dir.setText(d)

    def _checked_output_dir(self) -> Path | None:
        """The typed folder, or None once the user has been told why it was refused.

        ARCH RULE 23: a relative path ("test@example.com", or "" which is ".") resolves against
        the working directory — the 2026-12-14 chaos run wrote two reports into the repo root.
        """
        folder = Path(self._txt_dir.text())
        if folder.is_absolute():
            return folder
        show_error_dialog(self, self._txt_dir.text(), WE.REPORT_FOLDER_NOT_ABSOLUTE)
        return None

    def _apply_settings(self) -> None:
        folder = self._checked_output_dir()
        if folder is None:
            return  # refused; the worker keeps its previous folder
        from modules.report_scheduler import ReportConfig
        config = ReportConfig(
            output_dir     = folder,
            interval_hours = float(self._spin_hours.value()),
            enabled        = self._chk_enabled.isChecked(),
        )
        qs = QSettings("NetSentinel", "NetSentinel")
        qs.setValue("reports/enabled", config.enabled)
        qs.setValue("reports/interval_hours", config.interval_hours)
        qs.setValue("reports/output_dir", str(config.output_dir))
        if self._worker:
            self._worker.set_config(config)

    def _generate_now(self) -> None:
        # With a worker, the applied (already checked) folder is used, not the field's text.
        if not self._worker and self._checked_output_dir() is None:
            return  # refused; the user was told why
        self._btn_now.setEnabled(False)
        self._btn_now.setText("Generating…")
        if not self._worker:
            # No worker yet — generate inline (e.g., during smoke test)
            try:
                from modules.report_scheduler import ReportConfig, ReportScheduler
                config = ReportConfig(
                    output_dir     = Path(self._txt_dir.text()),
                    interval_hours = float(self._spin_hours.value()),
                    enabled        = True,
                )
                sched = ReportScheduler(store=self._store, config=config,
                                        on_saved=lambda p: self.on_report_saved(str(p)))
                sched.generate_now()
            except Exception as exc:
                self._show_report_failure(exc)
            self._btn_now.setEnabled(True)
            self._btn_now.setText("Generate Now")
            return
        self._worker.trigger_now()

    def _open_report(self, item: QListWidgetItem) -> None:
        path = item.data(Qt.ItemDataRole.UserRole)
        if path and Path(path).exists() and not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
            show_error_dialog(self, path, WE.REPORT_OPEN)

    def _open_output_folder(self) -> None:
        folder = self._checked_output_dir()
        if folder is None:
            return  # refused; nothing is created in the working directory
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            show_error_dialog(self, exc, WE.REPORT_FOLDER_OPEN)
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _export_pdf(self) -> None:
        """Generate a PDF report and prompt the user where to save it."""
        default_name = "netsentinel-report.pdf"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export PDF Report", str(user_home() / default_name),
            "PDF Files (*.pdf)",
            options=QFileDialog.Option.DontUseNativeDialog,
        )
        if not path:
            return

        from workers.base_worker import keep_until_finished
        from workers.report_pdf_worker import ReportPdfWorker
        self._btn_pdf.setEnabled(False)
        self._btn_pdf.setText("Making the PDF…")
        worker = ReportPdfWorker(self._store, path)
        worker.saved.connect(self._pdf_saved)
        worker.failed.connect(lambda exc: self._pdf_failed(exc, path))
        keep_until_finished(worker)
        worker.start()

    def _pdf_button_ready(self) -> None:
        self._btn_pdf.setEnabled(True)
        self._btn_pdf.setText("Export PDF")

    def _pdf_saved(self, path: str) -> None:
        # S9.2 — a finished export decides nothing, so it confirms the way every other export in
        # the app does. What fails here is the confirmation: it must not report the export as
        # failed (RULE-SURF1's inverse corollary, the S6.0 defect).
        self._pdf_button_ready()
        item = QListWidgetItem(path)            # also in the recent list
        item.setData(Qt.ItemDataRole.UserRole, path)
        self._report_list.insertItem(0, item)
        self._sync_list_visibility()
        from ui.widgets.toast import ToastManager
        ToastManager.show(f"{_s.STATUS_ICON_OK} Saved to {Path(path).name}", "success")

    def _pdf_failed(self, exc: Exception, path: str = "") -> None:
        from ui import print_pdf
        if isinstance(exc, NoPdfBackendError) and exc.html and path and print_pdf.can_print():
            nobody = NoPdfBackendError(str(exc))
            print_pdf.print_html(exc.html, path, lambda ok: self._pdf_saved(path) if ok else self._pdf_failed(nobody), self)
            return
        self._pdf_button_ready()
        if isinstance(exc, NoPdfBackendError):
            show_error_dialog(self, exc, WE.PDF_NO_ENGINE)
        else:
            show_error_dialog(self, exc, WE.EXPORT_PDF_REPORT, retry=self._export_pdf)

    def _copy_summary(self) -> None:
        try:
            from modules.report_scheduler import generate_status_summary
            text = generate_status_summary(self._store)
            from PyQt6.QtWidgets import QApplication
            QApplication.clipboard().setText(text)
        except Exception as exc:
            show_error_dialog(self, exc, WE.COPY_NETWORK_SUMMARY)
        else:
            from ui.widgets.toast import ToastManager
            ToastManager.show("Network summary copied to clipboard", "success")

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _sync_list_visibility(self) -> None:
        has_items = self._report_list.count() > 0
        self._report_list.setVisible(has_items)
        self._lbl_empty.setVisible(not has_items)
