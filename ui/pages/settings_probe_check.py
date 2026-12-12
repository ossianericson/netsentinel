"""Probe Targets card actions — "Test these targets" (audit B1) and "Use this network's
DNS servers" (audit B3a).

Mixed into SettingsPage. The card itself is built in settings_page.py
(``_build_probe_targets_card``), which stores the handles this mixin uses:
``_probe_inputs`` (field → QLineEdit), ``_probe_show(text, token)``,
``_probe_field_error(exc, verb)``, ``_probe_test_btn``, ``_probe_dns_btn`` and
``_probe_rows_box``.

The test runs the form's *unsaved* values off the GUI thread
(workers/probe_check_worker.py, RULE 4) and shows one ● row per target (RULE 6).
"""
from __future__ import annotations

import logging

from PyQt6.QtWidgets import QHBoxLayout, QLabel, QWidget

from ui import styles as _s

log = logging.getLogger(__name__)

TEST_LABEL = "Test these targets"
TESTING_LABEL = "Testing…"
SYSTEM_DNS_LABEL = "Use this network's DNS servers"
READING_DNS_LABEL = "Reading…"

#: Short name of each tested field, shown before the target on its row.
_KIND = {
    "ping_hosts": "Ping",
    "ipv6_ping_host": "IPv6 ping",
    "tcp_hosts": "TCP 443",
    "dns_servers": "DNS",
    "web_url": "Connection check",
    "logger_http_url": "HTTP check",
    "extra_http_urls": "HTTP check",
}


def _row_text(check) -> str:
    kind = _KIND.get(check.field, check.field)
    if check.ok:
        return f"{kind}  {check.target} — {check.ms:.0f} ms"
    return f"{kind}  {check.target} — {check.reason}"


class _ProbeCheckMixin:
    """"Test these targets" on the Probe Targets card."""

    def _on_probe_check_clicked(self) -> None:
        from modules.probe_settings import ProbeSettingsError, parse_probe_settings

        try:
            settings = parse_probe_settings({k: f.text() for k, f in self._probe_inputs.items()})
        except ProbeSettingsError as exc:
            self._probe_field_error(exc, "Not tested")
            return
        existing = getattr(self, "_probe_check_worker", None)
        if existing is not None:
            try:
                if existing.isRunning():
                    return  # a test is already running; its rows will arrive
            except RuntimeError:
                pass  # prior worker's C++ object already deleted via finished -> deleteLater()

        from workers.probe_check_worker import ProbeCheckWorker

        self._clear_probe_rows()
        self._probe_test_btn.setEnabled(False)
        self._probe_test_btn.setText(TESTING_LABEL)
        self._probe_show("Testing each target from this network. This takes a few seconds.")
        worker = ProbeCheckWorker(settings, parent=self)
        worker.result_ready.connect(self.on_probe_check_result)
        worker.error.connect(self._on_probe_check_error)
        worker.finished.connect(self._on_probe_check_finished)
        worker.finished.connect(worker.deleteLater)
        self._probe_check_worker = worker
        worker.start()

    def on_probe_check_result(self, results: list) -> None:
        """Show one ● row per tested target (GREEN answered, RED no answer)."""
        self._clear_probe_rows()
        layout = self._probe_rows_box.layout()
        for check in results:
            row = QWidget()
            row_lay = QHBoxLayout(row)
            row_lay.setContentsMargins(0, 0, 0, 0)
            row_lay.setSpacing(6)
            dot = QLabel("●")
            token = "GREEN" if check.ok else "RED"
            _s.themed_ss(dot, f"font-size:11px; color:{{{token}}}; background:transparent;")
            text = QLabel(_row_text(check))
            text.setWordWrap(True)
            _s.themed_ss(text, "font-size:11px; color:{TEXT_PRIMARY}; background:transparent;")
            row_lay.addWidget(dot)
            row_lay.addWidget(text, 1)
            layout.addWidget(row)
            self._probe_rows.append((check.ok, text.text()))
        answered = sum(1 for c in results if c.ok)
        summary = f"{answered} of {len(results)} targets answered."
        if answered < len(results):
            summary += (" A target with no answer is probably blocked on this network: "
                        "replace it and select Save.")
        summary += " Download, load-test, public IP and DNS leak addresses are not tested."
        self._probe_show(summary, "TEXT_PRIMARY" if answered == len(results) else "AMBER")

    def _on_probe_check_error(self, message: str) -> None:
        # The raw text goes to the log only (RULE-A2).
        log.warning("Probe Targets test failed: %s", message)
        self._probe_show("The test could not run. Try again; if it keeps failing, the app "
                         "log has the details.", "RED")

    def _on_probe_check_finished(self) -> None:
        try:
            self._probe_test_btn.setEnabled(True)
            self._probe_test_btn.setText(TEST_LABEL)
        except RuntimeError:
            pass  # the card was destroyed while the test ran

    # ── "Use this network's DNS servers" (audit B3a) ─────────────────────────

    def _on_system_dns_clicked(self) -> None:
        existing = getattr(self, "_system_dns_worker", None)
        if existing is not None:
            try:
                if existing.isRunning():
                    return  # already reading; the result will arrive
            except RuntimeError:
                pass  # prior worker's C++ object already deleted via finished -> deleteLater()

        from workers.probe_check_worker import SystemDnsWorker

        self._probe_dns_btn.setEnabled(False)
        self._probe_dns_btn.setText(READING_DNS_LABEL)
        worker = SystemDnsWorker(parent=self)
        worker.result_ready.connect(self.on_system_dns_result)
        worker.error.connect(self._on_system_dns_error)
        worker.finished.connect(self._on_system_dns_finished)
        worker.finished.connect(worker.deleteLater)
        self._system_dns_worker = worker
        worker.start()

    def on_system_dns_result(self, servers: list) -> None:
        """Fill the DNS resolvers field with this network's servers — unsaved."""
        if not servers:
            self._probe_show("This network did not report an IPv4 DNS server, so the DNS "
                             "resolvers field is unchanged.", "AMBER")
            return
        self._probe_inputs["dns_servers"].setText(", ".join(servers))
        self._probe_show(f"Filled in this network's DNS servers ({', '.join(servers)}). "
                         f"Select {TEST_LABEL} to check them, then Save.")

    def _on_system_dns_error(self, message: str) -> None:
        log.warning("Reading this network's DNS servers failed: %s", message)  # RULE-A2
        self._probe_show("Could not read this network's DNS servers, so the DNS resolvers "
                         "field is unchanged. Try again; the app log has the details.", "RED")

    def _on_system_dns_finished(self) -> None:
        try:
            self._probe_dns_btn.setEnabled(True)
            self._probe_dns_btn.setText(SYSTEM_DNS_LABEL)
        except RuntimeError:
            pass  # the card was destroyed while the worker ran

    def _clear_probe_rows(self) -> None:
        self._probe_rows = []
        layout = self._probe_rows_box.layout()
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
