"""
NetSentinel — entry point.

Network Security Scanner & Long-Term Connectivity Monitor.

Usage:
    python app.py

Or double-click the compiled executable.
"""

import logging
import sys
import os
import time

# ── Suppress CMD flashes + fix console decoding in the frozen exe ────────────
# On Windows, a library may call subprocess.Popen (for `route print`, `arp -a`, etc.)
# WITHOUT CREATE_NO_WINDOW, causing brief CMD flashes; and
# text-mode captures decode with the ANSI codepage while console tools emit OEM
# (RULE-WIN21). Both are handled by modules/console_codec.py, which lives in
# modules/ rather than here so that cli.py and svc.py -- separate PyInstaller
# entry points that never import app.py -- get the same fix. Installed before
# any network library loads.
from modules.console_codec import harden_stdio as _harden_stdio
from modules.console_codec import install as _install_console_codec

_install_console_codec()
_harden_stdio()

# The packed Linux program: before anything can start another one, which would inherit our libraries.
from modules.packed_linux import find_the_desktop as _find_the_desktop
from modules.packed_linux import give_others_their_own_libraries as _give_others_their_own_libraries
from modules.packed_linux import go_on_after_an_update as _go_on_after_an_update

_give_others_their_own_libraries()
_go_on_after_an_update()
_find_the_desktop()

from modules.app_paths import snap as _snap

if _snap() is not None:               # before anything asks for a password
    from modules import snap_passwords as _snap_passwords

    _snap_passwords.use()

if getattr(sys, "frozen", False):     # before anything imports matplotlib
    from modules.app_paths import get_app_data_dir as _user_data_dir
    from modules.chart_fonts import keep_font_list as _keep_font_list

    _keep_font_list(_user_data_dir() / "matplotlib")


def _plugin_imports() -> list[tuple[str, list[str]]]:
    """(module, names) of every import in the bundled hardware plugins.

    A plugin is a plain file, and imports its library when it runs: the build does not see it. Six of
    the ten could not work in the installed app, and it said so only once the password was typed.
    """
    import ast
    from modules.hw_detect import bundled_plugin_path
    found: dict[str, set[str]] = {}
    folder = bundled_plugin_path("plugins")
    for plugin in sorted(folder.glob("*_plugin.py")) if folder else ():
        for node in ast.walk(ast.parse(plugin.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    found.setdefault(alias.name, set())
            elif isinstance(node, ast.ImportFrom) and node.module:
                found.setdefault(node.module, set()).update(alias.name for alias in node.names)
    return [(module, sorted(names)) for module, names in sorted(found.items())]


def _smoke_test() -> None:
    """
    Headless import check used by CI and the post-build exe verification step.

    Run with:  python app.py --smoke   (source)
               NetSentinel.exe --smoke (bundled)

    Exits 0 on success, 1 on the first import failure.
    No display or QApplication is needed. What needs one is in _smoke_maps().
    """
    _failed: list[str] = []
    _checks = [
        "PyQt6.QtWidgets",
        "PyQt6.QtCore",
        "PyQt6.QtGui",
        "PyQt6.QtNetwork",
        "PyQt6.QtWebEngineWidgets",
        "PyQt6.QtWebChannel",
        "matplotlib.backends.backend_qtagg",
        "paho.mqtt.client",
        "nethelper.service",
        "nethelper.link_pcap",
        "nethelper.radio",
        "modules.capture",
        "modules.net_helper",
        "modules.plain_probes",
        "modules.oui_table",
        "workers.net_helper_worker",
        "ui.styles",
        "ui.dashboard",
        "ui.live_graph",
        "modules.rogue_device",
        "modules.stp_detector",
        "modules.storm_analyser",
        "modules.port_scanner",
        "modules.dns_correlator",
        "modules.network_diagnostics",
        "modules.report_exporter",
        "modules.network_logger",
        "modules.wifi_scanner",
        "modules.arp_monitor",
        "modules.arp_identity_triage",
        "modules.dhcp_detector",
        "modules.os_fingerprint",
        "modules.bandwidth_monitor",
        "modules.tls_checker",
        "modules.snmp_poller",
        "modules.scheduler",
        "ui.topology_widget",
        "modules.device_classifier",
        "modules.vendor_hints",
        "modules.device_identity",
        "modules.device_importance",
        "modules.device_baseline",
        "modules.evidence",
        "modules.device_admin",
        "modules.device_reenrichment",
        "modules.cve_admin",
        "modules.scan_persistence",
        "modules.scan_status_md",
        "modules.relevance",
        "modules.risk_scorer",
        "modules.syn_scanner",
        "modules.cve_lookup",
        "modules.credentialed_scan",
        "modules.combined_discovery",
        "modules.smb_enumerator",
        "modules.plugin_system",
        "modules.private_endpoint_checker",
        "modules.cloud_metadata",
        "modules.log_chart",
        "modules.mac_registry",
        "modules.name_resolver",
        "modules.network_benchmark",
        "modules.iot_baseline",
        "modules.root_cause_correlator",
        "modules.layer_watch",
        "modules.layer_watch_findings",
        "modules.layer_watch_probes",
        "modules.probe_check",
        "modules.probe_reachability",
        "modules.connection_timing",
        "modules.ipv6_health",
        "modules.path_mtu",
        "modules.modem_context",
        "modules.load_burst",
        "modules.settle_window",
        "modules.speed_drop_detector",
        "modules.speed_tester",
        "modules.speed_tester_servers",
        "modules.firewall_rules",
        "modules.alert_engine",
        "modules.alert_engine_cycle",
        "modules.alert_engine_checks5",
        "modules.service_escalation",
        "modules.proactive_digest",
        "modules.digest_bullets",
        "modules.notification_router",
        "modules.alert_audit",
        "modules.alert_remediation",
        "modules.app_paths",
        "modules.utils",
        "modules.maintenance_window",
        "modules.snmp_trap_receiver",
        "modules.syslog_receiver",
        "modules.trend_analyser",
        "modules.rest_api",
        "modules.ha_detector",
        "modules.internet_exposure",
        "modules.https_trust",
        "modules.internet_state",
        "modules.uptime_summary",
        "modules.dns_zone_scanner",
        "modules.dhcp_lease_scanner",
        "modules.chart_fonts",
        "modules.colours",
        "modules.console_codec",
        "modules.crash_net",
        "modules.diagnostic_report",
        "modules.environment_fingerprint",
        "modules.log_rotation",
        "modules.app_logging",
        "modules.version",
        "modules.app_health",
        "modules.app_health_catalogue",
        "ui.app_health_bridge",
        "ui.widgets.app_health_strip",
        "ui.widgets.connection_ladder",
        "modules.error_text",
        "modules.session_record",
        "ui.command_palette",
        "ui.empty_state",
        "ui.expanding_table",
        "modules.threat_intel",
        "modules.cert_monitor",
        "modules.availability_monitor",
        "workers.base_worker",
        "workers.scan_worker",
        "workers.speed_test_worker",
        "workers.availability_worker",
        "workers.probe_check_worker",
        "workers.reenrich_worker",
        "workers.cert_worker",
        "workers.threat_intel_worker",
        "ui.pages.diagnosis_page",
        "workers.diagnosis_worker",
        "modules.metric_store",
        "modules.lab_scenarios",
        "modules.diagnostic_card",
        "workers.service_worker",
        "workers.report_email_worker",
        "workers.report_pdf_worker",
        "workers.report_scheduler_worker",
        "workers.proactive_probe_worker",
        "workers.snmp_trap_worker",
        "workers.syslog_worker",
        "workers.rest_api_worker",
        "ui.guided_tour",
        "ui.pages.home_page",
        "ui.pages.overview_page",
        "ui.pages.history_page",
        "ui.pages.inventory_page",
        "ui.pages.uptime_page",
        "ui.pages.cert_page",
        "ui.pages.service_page",
        "ui.pages.reports_page",
        "ui.pages.snmp_trap_page",
        "ui.pages.syslog_page",
        "ui.pages.threat_intel_page",
        "ui.pages.geo_map_page",
        "ui.pages.network_doc_page",
        "ui.pages.notifications_page",
        "ui.pages.maintenance_page",
        "ui.pages.lab_mode_page",
        "ui.pages.mqtt_page",
        "ui.pages.speed_test_page",
        "ui.pages.connections_page",
        "ui.pages.cve_page",
        "ui.pages.dns_zone_page",
        "ui.pages.dhcp_lease_page",
        "ui.pages.ookla_cli_banner",
        "ui.pages.live_bandwidth_page",
        "ui.pages.wifi_heatmap_page",
        "ui.pages.home_automation_page",
        "ui.pages.trigger_builder_page",
        "ui.pages.ip_calculator_page",
        "ui.pages.baseline_page",
        "ui.pages.automation_page",
        "ui.pages.settings_page",
        "ui.pages.settings_probe_check",
        "ui.pages.timeline_page",
        "modules.digest_builder",
        "ui.pages.trend_page",
        "ui.skeleton",
        "modules.colours",
        "modules.deco_client",
        "modules.wifi_heatmap",
        "ui.pages.hardware_integration_page",
        "ui.pages.wifi_monitor_page",
        "workers.wifi_monitor_worker",
        "modules.passive_observer",
        "workers.passive_observer_worker",
        "modules.lldp_scanner",
        "workers.lldp_worker",
        "modules.health_score",
        "workers.health_worker",
        "ui.widgets.health_status_card",
        "modules.scheduled_speed_test",
        "modules.autostart",
        "modules.startup_task",
        "workers.autostart_worker",
    ]
    for _mod in _checks:
        try:
            __import__(_mod)
        except Exception as _exc:  # noqa: BLE001
            _failed.append(f"  FAIL  {_mod}: {_exc}")

    _by_plugins = _plugin_imports()
    if not _by_plugins:
        _failed.append("  FAIL  no hardware plugins in the app")
    for _mod, _names in _by_plugins:
        try:
            _got = __import__(_mod, fromlist=_names or [""])
            _lost = [n for n in _names if not hasattr(_got, n)]
            if _lost:
                raise ImportError(f"it has no {', '.join(_lost)}")
        except Exception as _exc:  # noqa: BLE001
            _failed.append(f"  FAIL  {_mod}, imported by a hardware plugin: {_exc}")

    from modules.oui_table import vendor
    if "Cisco" not in vendor("00:00:0c:00:00:01"):
        _failed.append("  FAIL  data/ieee_oui.tsv.gz: the list of makers is not in the app")

    if sys.platform.startswith("linux") and getattr(sys, "frozen", False):
        import subprocess
        if sys._MEIPASS in subprocess.run(["env"], capture_output=True, text=True).stdout:    # type: ignore[attr-defined]
            _failed.append("  FAIL  modules/packed_linux.py: what the app starts gets our libraries")
        if not _go_on_after_an_update():
            _failed.append("  FAIL  modules/packed_linux.py: an update would break the running app")
        from ui import linux_fonts
        _failed += [f"  FAIL  assets/fonts/{_name}: a font is not in the app (ui/linux_fonts.py)"
                    for _name in linux_fonts._FILES if not (linux_fonts._folder() / _name).is_file()]

    if _failed:
        print("smoke-test FAILED:\n" + "\n".join(_failed), file=sys.stderr)
        sys.exit(1)

    print("smoke-test OK")
    sys.exit(0)


def _smoke_maps(wait_s: float = 60.0) -> None:
    """Draw both maps in the built app: python app.py --smoke-maps, or NetSentinel.exe --smoke-maps.

    ``--smoke`` only imports. The interactive map also needs QtWebEngineProcess, its .pak files, the
    ICU data and cytoscape.min.js, and without one of them the page quietly shows the classic view.

    Exits 0 when both maps have drawn, 1 when one stays empty. As root on Linux the page has only its
    Classic view, so that one has to draw.
    """
    import time
    from PyQt6.QtWebEngineWidgets import QWebEngineView  # noqa: F401  before the QApplication
    from PyQt6.QtWidgets import QApplication
    app = QApplication(sys.argv[:1])
    from modules.utils_platform import web_engine_refuses_root
    from ui.pages.geo_map_page import _load_country_patches
    from ui.pages.network_map_page import NetworkMapPage

    countries = len(_load_country_patches("#808080", 1.0))
    page = NetworkMapPage()
    page.show()
    devices = [{"ip": f"192.0.2.{n}", "mac": f"02:00:00:00:00:{n:02x}"} for n in (1, 2, 3)]
    page.render(devices, gateway_ip="192.0.2.1", persist_cache=False)
    drawn: list = [0]
    until = time.monotonic() + wait_s
    while not drawn[-1] and time.monotonic() < until and page._web_view is not None:
        page._web_view.page().runJavaScript("window.cy ? cy.nodes().length : 0", drawn.append)
        pause = time.monotonic() + 0.5
        while time.monotonic() < pause:
            app.processEvents()
            time.sleep(0.01)
    view = ""
    if web_engine_refuses_root():
        drawn.append(len({d["ip"] for d in devices} & set(page.classic_widget._ip_map.values())))
        view = " (Classic view, started as root)"
    ok = bool(countries and drawn[-1])
    print(f"smoke-maps {'OK' if ok else 'FAILED'}: {drawn[-1]} devices on Network Map{view}, "
          f"{countries} outlines on Geolocation Map", file=sys.stdout if ok else sys.stderr, flush=True)
    os._exit(0 if ok else 1)     # the page's workers are still running


def _smoke_listen(listen_s: float = 1.0) -> None:
    """May this account listen to the network, in the way the app itself would? NetSentinel --smoke-listen.

    For the Linux packages: systemd starts their helper, and only a real question shows that it answers.
    It listens for a moment, changes nothing and needs no display.

    Exits 0 when it listened. Exits 1 when not, and names what is missing (modules/capture.py, missing()).
    """
    import threading
    from PyQt6.QtCore import QSettings
    from modules import capture, net_helper
    _switch_net_helper(QSettings("NetSentinel", "NetSentinel"))
    said: list = []
    asking = threading.Thread(target=lambda: said.append(capture.missing()))     # only the window may not wait for it
    asking.start()
    asking.join()
    missing = said[0]
    if not missing:
        listener = capture.Capture("frames", lambda _fact: None)
        listener.start()
        listener.join(listen_s)
        listener.stop()
        missing = str(listener.exception or "")
    way = "through the helper" if net_helper.in_use() else "by itself"
    print(f"smoke-listen {'FAILED: ' + missing if missing else 'OK'} ({way})", file=sys.stderr if missing else sys.stdout)
    net_helper.close()
    sys.exit(1 if missing else 0)


def _gather_alert_audit_findings() -> list:
    """Build the alert/notification-config findings list shared by
    --audit-alerts and --audit."""
    from PyQt6.QtCore import QSettings
    from modules.alert_audit import (
        audit_alert_config, audit_static_coverage, audit_source_tree,
        channels_from_settings,
    )
    from modules.alert_suppressor import (
        _default_rules, default_enabled, EscalationPolicy,
    )
    from modules.alert_sensitivity import apply_sensitivity, DEFAULT_SENSITIVITY
    from modules.alert_engine import rule_settings_key as _rk

    qs = QSettings("NetSentinel", "NetSentinel")

    def _settings_get(key: str, default=None):
        return qs.value(key, default)

    def _secret_get(key: str) -> str:
        try:
            import keyring
            return keyring.get_password("NetSentinel", key) or ""
        except Exception:
            return ""

    rules = _default_rules()
    for r in rules:
        r.enabled = qs.value(_rk(r.name), default_enabled(r.name), type=bool)
    sensitivity = qs.value("alerts/sensitivity", DEFAULT_SENSITIVITY, type=str)
    apply_sensitivity(rules, sensitivity)

    channels = channels_from_settings(_settings_get, _secret_get)

    rules_text = str(qs.value("notif/escalation_rules", "")).strip()
    if rules_text:
        policy_names = [r.strip() for r in rules_text.split(",") if r.strip()]
    else:
        policy_names = [r.name for r in rules if r.enabled]
    escalation_policies = [EscalationPolicy(rule_name=name) for name in policy_names]

    from pathlib import Path
    repo_root = Path(__file__).resolve().parent

    return (
        audit_alert_config(_settings_get, rules, channels, escalation_policies)
        + audit_static_coverage()
        + audit_source_tree(repo_root)
    )


def _audit_alerts() -> None:
    """
    Alert/notification configuration self-test.

    Usage:  python app.py --audit-alerts [--json]
    Exits 0 when every finding passes, 1 otherwise. No display required.
    This is a DIAGNOSTIC, not a CI gate — it is expected to exit 1 until
    every phase of the strict-opt-in-alerting plan has landed.
    """
    from modules.alert_audit import format_findings

    findings = _gather_alert_audit_findings()
    as_json = "--json" in sys.argv
    print(format_findings(findings, as_json=as_json))
    sys.exit(0 if all(f.ok for f in findings) else 1)


def _audit() -> None:
    """
    Combined alert-config + scan-guidance self-test.

    Usage:  python app.py --audit [--json]
    Runs everything --audit-alerts does, plus modules.scan_guidance_audit's
    CTA-routing / scan-state-wiring / guidance-render / grade-gating
    invariants. Exits 0 when every finding passes, 1 otherwise. This is a
    DIAGNOSTIC, not a CI gate.
    """
    from pathlib import Path
    from modules.alert_audit import format_findings
    from modules.scan_guidance_audit import run_all as _run_scan_guidance_audit

    repo_root = Path(__file__).resolve().parent
    findings = _gather_alert_audit_findings() + _run_scan_guidance_audit(repo_root)
    as_json = "--json" in sys.argv
    print(format_findings(findings, as_json=as_json))
    sys.exit(0 if all(f.ok for f in findings) else 1)


def _headless() -> None:
    """
    Headless / CLI mode.  No display or QApplication required.

    Usage:
        python app.py --headless [--output report.html] [--cidr 192.168.1.0/24]

    Runs Module 1 (device fingerprint) + optional CIDR scan, then writes an
    HTML report.  Exit code 0 = success, 1 = error.
    """
    import argparse
    parser = argparse.ArgumentParser(
        prog="NetSentinel",
        description="Headless device scan — no GUI required.",
    )
    parser.add_argument("--output", default="netsentinel_report.html",
                        help="Output HTML report path (default: netsentinel_report.html)")
    parser.add_argument("--cidr", default=None,
                        help="CIDR range to scan (e.g. 192.168.1.0/24). Defaults to local /24.")
    parser.add_argument("--flush-caches", dest="flush_caches", action="store_true", default=None,
                        help="Force-flush DNS/ARP/IPv6 caches before scanning "
                             "(default: on for home networks, off for VPN/corporate/large subnets)")
    parser.add_argument("--no-flush-caches", dest="flush_caches", action="store_false",
                        help="Never flush caches before scanning")
    args, _ = parser.parse_known_args()

    print("NetSentinel — headless scan")
    print(f"Output: {args.output}")

    try:
        from modules.utils import (
            get_offenders_path, flush_network_caches, get_local_ip,
            ping_sweep_subnet, ping_sweep_cidr,
        )
        from modules.rogue_device import scan as m1_scan
        from modules.report_exporter import generate_html

        do_flush = args.flush_caches
        if do_flush is None:
            from modules.network_environment import detect_environment
            do_flush = detect_environment().kind == "home"
        if do_flush:
            print("[1/4] Flushing caches…")
            flush_network_caches()
        else:
            print("[1/4] Skipping cache flush (non-home network, or disabled via --no-flush-caches)…")

        if args.cidr:
            print(f"[2/4] CIDR sweep: {args.cidr}…")
            ping_sweep_cidr(args.cidr, progress_cb=print)
        else:
            print("[2/4] Subnet sweep…")
            local_ip = get_local_ip()
            ping_sweep_subnet(local_ip, progress_cb=print)

        print("[3/4] Fingerprinting devices…")
        path = get_offenders_path()
        data = m1_scan(path)
        devices = data.get("devices", [])
        print(f"      {len(devices)} device(s) found, "
              f"{data.get('high_risk_count', 0)} HIGH RISK")

        print("[4/4] Writing report…")
        html = generate_html(module1_data=data)
        output_path = os.path.abspath(args.output)
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"Report saved: {output_path}")
        sys.exit(0)

    except Exception as exc:
        # S10.1 — the traceback stays: this is a diagnostic surface and it is the whole
        # point of it. What was missing is a first line a person can act on, instead of
        # the exception's own (Windows-localized) text (RULE-A2).
        import traceback

        from modules.error_text import explain
        explanation = explain(exc)
        print(f"The report could not be generated. "
              f"{explanation.why} {explanation.next_step}", file=sys.stderr)
        traceback.print_exc()
        sys.exit(1)


def _ensure_std_streams() -> None:
    """Guarantee ``sys.stderr``/``sys.stdout`` are writable before anything uses them.

    In a frozen **windowed** build PyInstaller gives the process no console, so both are
    ``None`` and the first ``print()`` or ``traceback.print_exc()`` would raise
    ``AttributeError``. The stderr replacement is redirected to a real file under
    ``get_app_data_dir()`` (RULE-23) so crash output survives; stdout is discarded, since
    nothing downstream reads it back.

    Extracted from ``main()`` so the encoding contract below is reachable by a test — the
    inline version could only be exercised by running the whole application.
    """
    if sys.stderr is None:
        try:
            from modules.utils import get_app_data_dir as _get_app_dir
            # RULE-WIN24: this handle is process-lifetime stderr — every
            # traceback.print_exc() and every _qt_message_handler write goes through it.
            # It must name a codec that can represent its own paths (a Devanagari
            # username makes the ANSI codepage fail deterministically) and must never
            # raise, so errors="replace" is as load-bearing as the codec itself.
            sys.stderr = open(  # noqa: SIM115
                str(_get_app_dir() / "netsentinel_stderr.log"), "a",
                encoding="utf-8", errors="replace",
            )
        except Exception:
            import io as _io
            sys.stderr = _io.StringIO()
    if sys.stdout is None:
        import io as _io
        sys.stdout = _io.StringIO()


#: Qt message type -> logging level, built on first use. Qt's enum lives in PyQt6, which
#: app.py deliberately does not import at module scope (``_check_pyqt`` has to run first
#: and report a missing install as prose, not an ImportError traceback).
_QT_LEVELS: dict = {}


def _qt_message_handler(msg_type, context, message) -> None:
    """Route Qt's own diagnostics into the application log instead of raw stderr.

    Qt writes through this callback, not through Python's ``logging`` — so "Unknown
    property cursor" (a QSS typo) and "QProcess: Destroyed while process is still
    running" used to reach ``netsentinel_stderr.log`` as bare undated lines, one
    indistinguishable from the same line written by a build six months earlier. As
    records they carry a timestamp and a level, which is what makes "does current code
    still emit this?" answerable at all (finding F4).

    Extracted from ``main()`` to module scope so the contract is reachable by a test;
    the inline version could only be exercised by running the whole application.

    Two things it must not do, because Qt calls it from inside native code on whichever
    thread emitted the message: raise, and touch a Qt object (RULE-WIN9).
    """
    try:
        if "Point size <= 0" in message:
            return  # matplotlib's QtAgg backend measures with pixel-size QFonts
        if not _QT_LEVELS:
            from PyQt6.QtCore import QtMsgType

            _QT_LEVELS.update({
                QtMsgType.QtDebugMsg:    logging.DEBUG,
                QtMsgType.QtInfoMsg:     logging.INFO,
                QtMsgType.QtWarningMsg:  logging.WARNING,
                QtMsgType.QtCriticalMsg: logging.ERROR,
                QtMsgType.QtFatalMsg:    logging.CRITICAL,
            })
        logging.getLogger("qt").log(
            _QT_LEVELS.get(msg_type, logging.WARNING), "%s", message
        )
    except Exception:
        # Raising inside a native Qt callback is worse than losing one message, so this
        # never propagates — but it leaves a record rather than nothing (RULE-SURF2).
        # Safe to log from here: logging handles a failing handler internally via
        # handleError() and does not raise back out at us.
        logging.getLogger("qt").debug("qt message handler failed", exc_info=True)


#: The plain-English body for a crash. `_fatal`'s other callers — the Python-version
#: and missing-PyQt checks — already pass actionable prose, so this belongs at the
#: traceback call sites rather than inside `_fatal` (RULE-A2 without regressing the
#: two messages that were already right).
_CRASH_BODY = (
    "NetSentinel hit an unexpected error and has to close.\n\n"
    "You can save a diagnostic report describing this PC's locale settings, the "
    "sessions that ended unexpectedly, and the tail of the app's own error logs."
)


def _save_crash_report() -> "str | None":
    """Write a diagnostic report from the fatal dialog. Returns its path, or None.

    Reaches `modules.diagnostic_report` directly rather than through
    `ui.widgets.feedback_dialog.write_diagnostic_report()`, which does the same
    job for the two calm surfaces. This one runs on the crash path, where the UI
    layer is exactly the thing that may have just failed, so it imports no part
    of it.

    The report is worth more than the traceback beside it: `crash_net`'s
    `_excepthook` writes that traceback to `netsentinel_exceptions.log` *before*
    invoking this notifier, so `build_report()` tails it back in with the
    environment fingerprint and session history wrapped around it.
    """
    try:
        from PyQt6.QtWidgets import QApplication

        from modules.diagnostic_report import write_report

        _inst = QApplication.instance()
        return write_report(app_version=_inst.applicationVersion() if _inst else "")
    except Exception:
        return None  # the crash handler must not raise; the caller says so plainly


def _crash_notifier(title: str, text: str) -> None:
    """The `on_unhandled` callback handed to `crash_net.install()`.

    `crash_net` calls `on_unhandled(title, traceback_text)` and knows nothing
    about how it is presented — passing `_fatal` straight through would put the
    raw traceback back into the dialog's main text and silently restore the
    RULE-A2 violation this exists to fix.
    """
    _fatal(title, _CRASH_BODY, details=text)


def _fatal(title: str, message: str, details: "str | None" = None) -> None:
    """Show an error in a way that is visible even when --windowed hides the console.

    *message* is what the user reads and must already be plain English; *details*
    is the raw traceback, which goes behind Qt's collapsible "Show Details..."
    pane and into the fallback log, never into the dialog's main text (RULE-A2,
    RULE-A1). Callers with no traceback — the startup precondition checks — pass
    no *details* and get the dialog exactly as it was.

    Only the GUI thread may construct widgets. PyQt6 routes an exception escaping
    ``QThread.run()`` through ``sys.excepthook``, so this function is legitimately
    entered on a worker thread — and building a ``QMessageBox`` there is undefined
    behaviour, which would turn a containable worker failure into a native fault or
    a Not-Responding hang. Off the GUI thread we therefore log and return, leaving
    the app running; ``_excepthook`` has already written the full traceback to
    ``netsentinel_exceptions.log`` before calling us.
    """
    on_gui_thread = True
    try:
        from PyQt6.QtCore import QThread as _QThread
        from PyQt6.QtWidgets import QApplication as _QApplication
        _inst = _QApplication.instance()
        if _inst is not None:
            on_gui_thread = _QThread.currentThread() == _inst.thread()
    except Exception:
        pass  # Qt unavailable this early — assume GUI thread and try the dialog

    dialog_shown = False
    if on_gui_thread:
        try:
            from PyQt6.QtWidgets import QApplication, QMessageBox
            QApplication.instance() or QApplication(sys.argv)
            msg = QMessageBox()
            msg.setIcon(QMessageBox.Icon.Critical)
            msg.setWindowTitle(title)
            msg.setText(message)
            save_btn = copy_btn = None
            if details:
                # Qt's own collapsible pane: one click away for whoever wants it,
                # invisible to everyone who does not.
                msg.setDetailedText(details)
                # Offered only alongside a traceback. The detail-less callers are
                # startup precondition failures whose message already tells the
                # user exactly what to do, and a report button there adds a step
                # to an already-solved problem.
                save_btn = msg.addButton("Save report", QMessageBox.ButtonRole.ActionRole)
                copy_btn = msg.addButton("Copy details", QMessageBox.ButtonRole.ActionRole)
            msg.addButton(QMessageBox.StandardButton.Close)
            msg.exec()
            dialog_shown = True

            clicked = msg.clickedButton()
            if save_btn is not None and clicked is save_btn:
                saved = _save_crash_report()
                _report_result = QMessageBox()
                if saved:
                    from modules.diagnostic_report import REDACTION_NOTE
                    _report_result.setWindowTitle("Diagnostic report saved")
                    _report_result.setText(f"Saved to:\n\n{saved}\n\n{REDACTION_NOTE}")
                else:
                    _report_result.setIcon(QMessageBox.Icon.Warning)
                    _report_result.setWindowTitle("Diagnostic report not saved")
                    _report_result.setText(
                        "The report could not be written — the NetSentinel data "
                        "folder may be full or read-only."
                    )
                _report_result.exec()
            elif copy_btn is not None and clicked is copy_btn:
                _clip = QApplication.clipboard()
                if _clip is not None:
                    _clip.setText(details or "")
        except Exception:
            pass  # dialog unavailable — fall through to the last-resort writer

    if not dialog_shown:
        # Last resort: write to a log file next to the exe
        import traceback
        log_path = os.path.join(os.path.dirname(sys.executable), "netsentinel_error.log")
        try:
            from modules.utils import get_app_data_dir
            log_path = os.path.join(get_app_data_dir(), "netsentinel_error.log")
        except Exception:
            pass  # fall back to exe-dir path if AppData is unavailable
        try:
            # encoding is explicit and errors are replaced because this is the
            # handler of last resort: the traceback routinely carries characters
            # outside the machine's ANSI codepage (non-Latin usernames in paths,
            # this repo's own "→"/"✅" source lines quoted into the frame list),
            # and UnicodeEncodeError is a ValueError, so an OSError-only guard
            # would let it escape and skip the sys.exit(1) below.
            with open(log_path, "w", encoding="utf-8", errors="replace") as f:
                # `details` is written too: this branch runs when no dialog could
                # be built at all, so the file is the only artefact that will ever
                # exist — a summary without the traceback would be a strictly
                # worse record than the one this replaced.
                f.write(f"{title}\n{message}\n\n")
                if details:
                    f.write(f"{details}\n\n")
                traceback.print_exc(file=f)
        except Exception:
            pass  # non-fatal — a last-resort handler must never raise

    # Only the GUI thread terminates the process. sys.exit() on a worker thread
    # would merely end that thread, and killing the app over a containable worker
    # error is the regression this guard exists to prevent.
    if on_gui_thread:
        sys.exit(1)


def _check_python_version():
    if sys.version_info < (3, 9):
        _fatal(
            "Python version error",
            f"Python 3.9 or later is required.\nYou are running Python {sys.version}",
        )


def _check_pyqt():
    try:
        import PyQt6  # noqa: F401
    except ImportError:
        _fatal(
            "Missing dependency",
            "PyQt6 is not installed.\nRun:  pip install -r requirements.txt",
        )


# ── Post-Dashboard wiring helpers ────────────────────────────────────────────

def _wire_logging(window, passive_observer_worker, snmp_trap_worker, syslog_worker):
    passive_observer_worker.observation_ready.connect(window._on_passive_observation)
    snmp_trap_worker.trap_received.connect(window._snmp_trap_page.on_trap_received)
    snmp_trap_worker.trap_received.connect(window._log_hub_page.on_snmp_trap)
    snmp_trap_worker.status.connect(window._snmp_trap_page.on_status)
    snmp_trap_worker.error.connect(window._snmp_trap_page.on_error)
    syslog_worker.message_received.connect(window._syslog_page.on_message_received)
    syslog_worker.message_received.connect(window._log_hub_page.on_syslog_message)
    syslog_worker.status.connect(window._syslog_page.on_status)
    syslog_worker.error.connect(window._syslog_page.on_error)
    window._log_hub_page.start_logger_requested.connect(window._log_hub_page.show_network_log)


def _wire_notifications(window, alerts, notif_router, maint_manager, report_worker):
    notif_router.set_toast_callback(window._show_alert_toast)
    window._trigger_page.set_maintenance_checker(maint_manager.is_suppressed)
    window._notifications_page.set_router(notif_router)
    window._notifications_page.set_alert_engine(alerts)
    if hasattr(window, "_shared_alert_drawer"):
        window._shared_alert_drawer.set_router(notif_router)
    window._maintenance_page.set_manager(maint_manager)
    window._diagnosis_page.set_maintenance_manager(maint_manager)
    report_worker.report_saved.connect(window._reports_page.on_report_saved)
    report_worker.error.connect(window._reports_page.on_worker_error)
    window._reports_page.set_worker(report_worker)

    # Load persisted alert dependency trees and push them into the live engine
    from ui.pages.notif_dep_card import _load_deps as _load_alert_deps
    for _dep in _load_alert_deps():
        _parent   = _dep.get("parent", "")
        _children = _dep.get("children", [])
        if _parent and _children:
            alerts.set_dependency_map(_parent, _children)

    # Keep the live engine in sync when the user adds/removes dependencies in the UI
    window._notifications_page.notify_dep_changed.connect(
        lambda parent, children: alerts.set_dependency_map(parent, children)
    )


def _escalate_unread(alerts, store, notif_router, sent: set) -> None:
    """Deliver again the alerts that nobody acknowledged in time (F-21).

    ``sent`` holds what went out since the start: when the history cannot be written (disk full),
    the same alert must not go out again every minute, and the app must not close.
    """
    from modules.alert_types import AlertFired

    try:
        due = [item for item in alerts.check_escalations(store) if item["alert_row"]["id"] not in sent]
    except Exception:
        return
    for item in due:
        row, policy = item["alert_row"], item["policy"]
        escalation = AlertFired(
            rule_name=row.get("rule_name", ""),
            rule_type=row.get("rule_type", "") or "",
            host=row.get("host", "") or "",
            message=f"[ESCALATED] {row.get('message', '')}",
            severity=row.get("severity", "WARNING") or "WARNING",
            ts=int(row.get("ts", 0) or 0),
        )
        delivered = any(
            notif_router.dispatch_escalation(escalation, ch_name)
            for ch_name in policy.notify_channels
        )
        if delivered:
            sent.add(row["id"])
            try:
                store.mark_alert_escalated(row["id"])
            except Exception as exc:
                logging.getLogger("netsentinel.monitors").warning(
                    "The escalation of alert %s was not stored: %s", row["id"], exc)


def _wire_monitoring(window, avail_worker, cert_worker, svc_worker, alerts, notif_router, store):
    avail_worker.cycle_done.connect(window._history_page.on_cycle_done)
    avail_worker.cycle_done.connect(window._inventory_page.on_cycle_done)
    avail_worker.cycle_done.connect(window._uptime_page.on_cycle_done)
    # This worker pings the internet hosts; LAN devices reach the Dashboard through
    # Dashboard._on_avail_cycle_done.
    avail_worker.cycle_done.connect(window._home_page.on_cycle_done)
    avail_worker.cycle_done.connect(window._overview_page.on_cycle_done)

    window._cert_worker = cert_worker
    cert_worker.check_done.connect(window._cert_page.on_check_done)
    cert_worker.check_done.connect(window._on_tls_check_done)
    cert_worker.error.connect(
        lambda msg: window._nav_set_scan_state("TLS & Exposure", "error", error=msg)
    )
    _cert_targets = window._cert_page._load_targets()
    if _cert_targets:
        from modules.cert_monitor import CertTarget as _CertTarget
        cert_worker.set_targets([
            _CertTarget(host=t["host"], ports=t.get("ports", [443]), label=t.get("label", ""))
            for t in _cert_targets
        ])
    def _on_certs_changed(targets: list) -> None:
        cert_worker.set_targets(targets)
        cert_worker.run_now()       # or a host just added shows nothing for up to an hour

    window._cert_page.certs_changed.connect(_on_certs_changed)

    svc_worker.check_done.connect(window._service_page.on_check_done)
    _svc_targets = window._service_page._load_targets()
    if _svc_targets:
        from modules.service_monitor import ServiceTarget as _SvcTarget
        svc_worker.set_targets([_SvcTarget(t["host"], t["port"], t.get("label", "")) for t in _svc_targets])
    window._service_page.services_changed.connect(svc_worker.set_targets)
    window._service_page.check_now_requested.connect(svc_worker.check_now)

    # ── Sprint 1: SERVICE_DOWN escalation ──────────────────────────────────────
    # The plain "unreachable" toast above fires immediately. When escalation is
    # enabled, run DiagnosticEngine classification in the background (via the
    # existing ServiceDiagnosticsWorker, RULE 4 — never block the main thread)
    # and dispatch a richer follow-up on the SAME rule_type=SERVICE_DOWN a few
    # seconds later, explaining *why* (filtered / local / real outage).
    import time as _time
    from PyQt6.QtCore import QSettings
    from modules.alert_types import AlertFired
    from modules.scan_persistence import persist_alert
    from modules.service_escalation import (
        ServiceEscalationTracker, layer_to_message, parse_service_key,
        to_alert_severity,
    )
    from workers.service_diagnostics_worker import ServiceDiagnosticsWorker

    _escalation_tracker = ServiceEscalationTracker()
    _escalation_workers: list = []  # keep QThread refs alive until they finish

    def _persist_alert(a) -> None:
        # Sprint 4: persist every fired alert so modules.digest_bullets has
        # overnight history to summarize — nothing wrote to alert_fired before
        # this sprint, so get_recent_alerts()-backed digest bullets would
        # otherwise always report "nothing happened" in the live app.
        try:
            persist_alert(store, a)
        except Exception:
            pass  # non-fatal — persistence failure must not block notification delivery

    def _escalation_enabled() -> bool:
        return QSettings("NetSentinel", "NetSentinel").value(
            "notif/service_escalation_enabled", True, type=bool
        )

    def _run_service_escalation(alert) -> None:
        host, port = parse_service_key(alert.host)
        if not host or not _escalation_tracker.should_escalate(host, port):
            return
        _escalation_tracker.mark_escalated(host, port)

        worker = ServiceDiagnosticsWorker(custom_host=host)

        def _cleanup() -> None:
            _escalation_workers.remove(worker)
            worker.deleteLater()

        def _on_result(result, _rule_name=alert.rule_name, _key=alert.host) -> None:
            ui_severity, message = layer_to_message(result.failure_layer, host, port)
            escalation = AlertFired(
                rule_name=_rule_name,
                rule_type="SERVICE_DOWN",
                host=_key,
                message=message,
                severity=to_alert_severity(ui_severity),
                ts=int(_time.time()),
                cta_page="Service Diagnostics",
                cta_filter=host,
            )
            notif_router.dispatch(escalation)
            window._surface_alert_in_app(escalation)
            window._home_page.on_alert(escalation)
            _persist_alert(escalation)

        # An error needs no handler: the plain SERVICE_DOWN toast already fired.
        worker.result_ready.connect(_on_result)
        worker.finished.connect(_cleanup)   # result_ready comes while the thread still runs
        _escalation_workers.append(worker)
        worker.start()

    def _on_svc_check(results: list) -> None:
        fired = alerts.evaluate_service_checks(results)
        for a in fired:
            window._surface_alert_in_app(a)
            window._home_page.on_alert(a)
            _persist_alert(a)
            if a.rule_type == "SERVICE_DOWN" and not a.is_resolution and _escalation_enabled():
                _run_service_escalation(a)
        window._overview_page.on_svc_done(results)

    svc_worker.check_done.connect(_on_svc_check)

    def _on_cert_check(results: list) -> None:
        fired = alerts.evaluate_cert_checks(results)
        for a in fired:
            window._surface_alert_in_app(a)
            window._home_page.on_alert(a)
            _persist_alert(a)
        window._overview_page.on_cert_done(results)

    cert_worker.check_done.connect(_on_cert_check)

    # V6 Sprint 2 — RTT_ANOMALY: per-host mean+2sigma baseline, refreshed hourly
    # (7-day history queries per host are too costly to redo every cycle).
    from modules.alert_baseline import BaselineLearner
    from PyQt6.QtCore import QTimer as _QTimer

    _baseline_learner = BaselineLearner()

    def _refresh_baselines() -> None:
        try:
            _baseline_learner.refresh(store)
        except Exception:
            pass  # non-fatal — anomaly checks just skip hosts with no baseline yet

    _refresh_baselines()
    _baseline_timer = _QTimer(window)
    _baseline_timer.setInterval(3600_000)
    _baseline_timer.timeout.connect(_refresh_baselines)
    _baseline_timer.start()

    # ── Alert Escalation (F-21) — re-deliver alerts unacknowledged past their
    # configured wait threshold via the escalation channel. Policies are kept
    # current by NotificationsPage._apply_to_engine(); this timer just checks
    # for due escalations and dispatches/marks them.
    _escalated: set = set()
    _escalation_timer = _QTimer(window)
    _escalation_timer.setInterval(60_000)
    _escalation_timer.timeout.connect(lambda: _escalate_unread(alerts, store, notif_router, _escalated))
    _escalation_timer.start()

    def _on_cycle(result_dict: dict) -> None:
        fired = alerts.evaluate_cycle(result_dict)
        fired += alerts.evaluate_internet_checks(result_dict)   # ignores the home devices' cycles

        # V6 Sprint 1 — JITTER_HIGH: sustained jitter over the last 10 min per host.
        jitter_by_host: dict = {}
        for host in result_dict.get("states", {}):
            try:
                pts = store.query_rtt_history(host, hours=10.0 / 60.0)
            except Exception:
                pts = []
            vals = [p.jitter_ms for p in pts if p.jitter_ms is not None and p.jitter_ms >= 0]
            if vals:
                jitter_by_host[host] = vals
        fired += alerts.evaluate_jitter_checks(jitter_by_host)

        # V6 Sprint 2 — RTT_ANOMALY: per-host baseline, gated on Baseline.is_mature.
        rtts_by_host = {h: r for h, r in result_dict.get("rtts", {}).items() if r >= 0}
        fired += alerts.evaluate_rtt_anomaly_checks(rtts_by_host, _baseline_learner)

        for a in fired:
            window._surface_alert_in_app(a)
            window._home_page.on_alert(a)
            window._overview_page.on_alert(a)
            _persist_alert(a)
        if result_dict.get("internet"):          # once a minute, from the internet monitor
            window._notice_network_change()

    avail_worker.cycle_done.connect(_on_cycle)

    # Signal Quality Phase 4 (C3) — this worker only ever monitors the internet probe
    # hosts (8.8.8.8 / 1.1.1.1 by default); the worker that watches the LAN, including the gateway,
    # is built in ui/scan_wiring.py and until now reached only HistoryPage
    # and MQTT, so losing the gateway produced history but never an alert. Publish
    # the handler so that worker feeds this same engine instance — one hookup, so
    # HOST_DOWN's edge trigger and outage dedup stay shared rather than duplicated.
    window._alert_cycle_handler = _on_cycle


def _wire_speedtest_scheduling(window, worker, alerts, store, health=None):
    """
    Sprint 3 — scheduled speed test.  ``worker`` is a ProactiveProbeWorker
    running modules.scheduled_speed_test.run_scheduled_speed_test().  Each
    completed probe is evaluated against the BASELINE_DROP rule; a fired
    alert flows through the same window._surface_alert_in_app() +
    window._home_page.on_alert() path every other evaluate_* caller uses.

    Sprint 4: also persists via scan_persistence.persist_alert() so
    modules.digest_bullets._speed_trend_bullet() has overnight BASELINE_DROP
    history to summarize in the Morning Briefing.
    """
    from modules.app_health_catalogue import SCHEDULED_SPEED_TEST
    from modules.scan_persistence import persist_alert

    def _on_probe_done(result) -> None:
        if getattr(result, "failed", False):
            return  # S1 — the server stopped answering; nothing was measured, so no drop
        if getattr(result, "low_accuracy", False):
            return  # last-resort backend: not comparable with the saved history
        fired = alerts.evaluate_baseline_metrics(
            result.download_mbps, result.prior_downloads,
            current_sinr=result.current_sinr, prior_sinr=result.prior_sinr,
            server_name=result.server_name, prior_servers=result.prior_servers,
        )
        for a in fired:
            window._surface_alert_in_app(a)
            window._home_page.on_alert(a)
            try:
                persist_alert(store, a)
            except Exception:
                pass  # non-fatal — persistence failure must not block notification delivery

    def _on_probe_error(_msg: str) -> None:
        pass  # non-fatal — the worker retries automatically on its next interval

    worker.probe_done.connect(_on_probe_done)
    worker.error.connect(_on_probe_error)

    def _on_auto_speedtest_changed(enabled: bool, interval_hours: int) -> None:
        worker.set_interval(interval_hours * 3600)
        if enabled and not worker.isRunning():
            worker.start()
        elif not enabled and worker.isRunning():
            worker.stop()
            worker.wait(3000)
        if not enabled and health is not None:
            # S4.4c — a schedule the user switched off is not a schedule that is failing,
            # and a stopped worker will never emit the success that would resolve it.
            health.report_ok(SCHEDULED_SPEED_TEST.key)

    window._speed_test_page.auto_speedtest_changed.connect(_on_auto_speedtest_changed)


def _wire_port_sweep(window, worker, alerts, store, cert_worker):
    """V6 Sprint 3.1/3.3/3.5 — nightly port-scan sweep of known devices,
    diffed against the prior sweep for NEW_OPEN_PORT alerts.  Also drives
    3.3 auto-TLS enrolment (hosts with 443/8443 open feed the Cert page)
    and 3.5 scan-registry freshness (reuses the "Port Scan (TCP)" label
    already shown on the Security Overview Scan Status card)."""
    from modules.scan_persistence import persist_alert

    def _on_probe_done(report) -> None:
        for a in alerts.evaluate_port_sweep_checks(report):
            window._surface_alert_in_app(a)
            window._home_page.on_alert(a)
            try:
                persist_alert(store, a)
            except Exception:
                pass  # non-fatal — persistence failure must not block notification delivery
        try:
            from modules.cert_auto_enroll import auto_enroll_from_sweep
            window._cert_page.merge_auto_targets(
                auto_enroll_from_sweep(report.all_devices, cert_worker.get_targets())
            )
        except Exception:
            pass  # non-fatal — auto-enrolment failure must not block the sweep's own alerts
        window._nav_set_scan_state(
            "Port Scan (TCP)", "fresh", ts=time.time(),
            verdict=f"{len(report.new_ports)} new open port(s) across {len(report.all_devices)} device(s)",
        )

    def _on_probe_error(msg: str) -> None:
        window._nav_set_scan_state("Port Scan (TCP)", "error", error=msg)

    worker.probe_done.connect(_on_probe_done)
    worker.error.connect(_on_probe_error)


def _wire_cve_recheck(window, worker, alerts, store):
    """V6 Sprint 3.2/3.5 — scheduled CVE re-check for already-fingerprinted
    services, diffed against cve_lifecycle for NEW_CVE alerts."""
    from modules.scan_persistence import persist_alert

    def _on_probe_done(report) -> None:
        for a in alerts.evaluate_cve_recheck_checks(report):
            window._surface_alert_in_app(a)
            window._home_page.on_alert(a)
            try:
                persist_alert(store, a)
            except Exception:
                pass  # non-fatal — persistence failure must not block notification delivery
        window._nav_set_scan_state(
            "CVE Lookup", "fresh", ts=time.time(),
            verdict=f"{len(report.new_cves)} new CVE(s) found",
        )

    def _on_probe_error(msg: str) -> None:
        window._nav_set_scan_state("CVE Lookup", "error", error=msg)

    worker.probe_done.connect(_on_probe_done)
    worker.error.connect(_on_probe_error)


def _wire_exposure_watch(window, worker, alerts, store):
    """V6 Sprint 3.4/3.5 — weekly internet-exposure check, diffed against the
    prior week's snapshot for NEW_EXPOSURE alerts."""
    from modules.scan_persistence import persist_alert

    def _on_probe_done(report) -> None:
        for a in alerts.evaluate_exposure_checks(report):
            window._surface_alert_in_app(a)
            window._home_page.on_alert(a)
            try:
                persist_alert(store, a)
            except Exception:
                pass  # non-fatal — persistence failure must not block notification delivery
        window._nav_set_scan_state(
            "Exposed to Internet", "fresh", ts=time.time(),
            verdict=f"{len(report.new_exposed)} newly exposed port(s)",
        )

    def _on_probe_error(msg: str) -> None:
        window._nav_set_scan_state("Exposed to Internet", "error", error=msg)

    worker.probe_done.connect(_on_probe_done)
    worker.error.connect(_on_probe_error)


def _wire_arp_watch(window, worker, alerts, store):
    """V6 Sprint 4.1 — background ARP spoof watch. ``worker`` is a
    ProactiveProbeWorker running modules.arp_watch.run_arp_watch_cycle() on a
    fixed interval, independent of whether the ARP Spoof Watch page is open."""
    from ui.styles import RED

    from modules.scan_persistence import persist_alert

    from modules.arp_identity_triage import actionable_events

    def _on_probe_done(report) -> None:
        for a in alerts.evaluate_arp_watch_checks(report):
            window._surface_alert_in_app(a)
            window._home_page.on_alert(a)
            try:
                persist_alert(store, a)
            except Exception:
                pass  # non-fatal — persistence failure must not block notification delivery
        # The registry records the RUN's health; the dot additionally signals a
        # live detection, which "fresh" has no colour for. Events the identity
        # triage judged harmless (DHCP reassignment, same device with a new
        # MAC) are Info rows, not detections — they leave the dot alone.
        actionable = actionable_events(report.events)
        if actionable:
            verdict = f"{len(actionable)} ARP spoofing event(s)"
        elif report.events:
            verdict = f"No ARP spoofing seen ({len(report.events)} harmless address change(s))"
        else:
            verdict = "No ARP spoofing seen"
        window._nav_set_scan_state("ARP Spoof Watch", "fresh", verdict=verdict)
        if actionable:
            window._set_flyout_dot("ARP Spoof Watch", RED)

    def _on_probe_error(msg: str) -> None:
        # RULE-SURF1: "" is the never-run colour — an erroring watch used to be
        # indistinguishable from one that had never started.
        window._nav_set_scan_state("ARP Spoof Watch", "error", error=msg)

    worker.probe_done.connect(_on_probe_done)
    worker.error.connect(_on_probe_error)


def _wire_arp_identity_context(alerts, store) -> None:
    """Give AlertEngine's ARP triage the device history and the user's saved
    "known device identity change" marks. Read per capture window, so a mark
    saved on the ARP Spoof Watch page applies to the very next event. With
    ``arp/identity_triage`` off no history is passed: takeovers alert as before
    the triage existed, and the MITM vetoes still apply."""
    from modules.arp_identity_triage import context_from_store
    from ui.scan_settings import get_known_identity_changes, is_arp_identity_triage_enabled

    def _factory():
        if store is None or not is_arp_identity_triage_enabled():
            return None
        return context_from_store(store, get_known_identity_changes())

    alerts.set_arp_identity_context(_factory)


def _wire_dhcp_watch(window, worker, alerts, store):
    """V6 Sprint 4.2 — background rogue DHCP watch. ``worker`` is a
    ProactiveProbeWorker running modules.dhcp_watch.run_dhcp_watch_cycle() on
    a fixed interval, independent of whether the DHCP Rogue Monitor page is
    open."""
    from ui.styles import RED

    from modules.scan_persistence import persist_alert

    def _on_probe_done(report) -> None:
        for a in alerts.evaluate_dhcp_watch_checks(report):
            window._surface_alert_in_app(a)
            window._home_page.on_alert(a)
            try:
                persist_alert(store, a)
            except Exception:
                pass  # non-fatal — persistence failure must not block notification delivery
        window._nav_set_scan_state(
            "DHCP Rogue Monitor", "fresh",
            verdict=f"{len(report.rogue_offers)} rogue DHCP offer(s)" if report.rogue_offers
                    else "No rogue DHCP servers seen",
        )
        if report.rogue_offers:
            window._set_flyout_dot("DHCP Rogue Monitor", RED)

    def _on_probe_error(msg: str) -> None:
        window._nav_set_scan_state("DHCP Rogue Monitor", "error", error=msg)

    worker.probe_done.connect(_on_probe_done)
    worker.error.connect(_on_probe_error)


def _wire_trend_forecast(window, worker, alerts, store):
    """V6 Sprint 2 — TREND_FORECAST.  ``worker`` is a ProactiveProbeWorker
    running modules.trend_analyser.run_full_trend_report() hourly.  Each
    completed report is evaluated against the TREND_FORECAST rule; fired
    early-warning alerts flow through the same toast/home-page/persist path
    every other evaluate_* caller uses."""
    from modules.scan_persistence import persist_alert

    def _on_probe_done(report) -> None:
        for a in alerts.evaluate_trend_checks(report):
            window._surface_alert_in_app(a)
            window._home_page.on_alert(a)
            try:
                persist_alert(store, a)
            except Exception:
                pass  # non-fatal — persistence failure must not block notification delivery

    def _on_probe_error(_msg: str) -> None:
        pass  # non-fatal — the worker retries automatically on its next interval

    worker.probe_done.connect(_on_probe_done)
    worker.error.connect(_on_probe_error)


def _wire_monitor_error_surface(window, workers_by_name: dict) -> None:
    """G6 — avail/cert/svc/health/passive_observer/trend all define an
    ``error`` signal but nothing connected it, so a persistent failure showed
    stale data with zero indication. One shared quiet slot per worker: log it.

    The *surface* is the Home app-health strip, not this handler. Each of these
    six workers is wired to its own ``MONITORS[...]`` condition by
    ``_report_worker_health`` long before this runs, so the failure is already
    on screen and stays there while the fault does. S10.2 retired the one-time
    status-bar note this used to write (S4.3's ``note=False``): the strip
    survives the next status write (matrix F2-G6) and, unlike the note, shows a
    failure raised before any of this wiring existed."""
    log = logging.getLogger("netsentinel.monitors")

    def _make_handler(name: str):
        def _on_error(msg: str) -> None:
            log.warning("%s monitor error: %s", name, msg)
        return _on_error

    for _name, _worker in workers_by_name.items():
        _worker.error.connect(_make_handler(_name))


def _create_app_health():
    """S3 (D1, D3) — the one in-memory registry of "NetSentinel can't see X" conditions.

    Every transition is also recorded in the D4 app log, so a condition that came and
    went before anyone looked is still visible afterwards. Repeats are not logged — the
    registry only notifies on raise and resolve.
    """
    from modules.app_health import AppHealth

    log = logging.getLogger("netsentinel.app_health")

    def _record(cond) -> None:
        if cond.resolved_at is None:
            log.warning("condition raised: %s — %s (%s)", cond.key, cond.what, cond.detail)
        else:
            log.info("condition resolved: %s after %d failure(s)", cond.key, cond.count)

    health = AppHealth()
    health.subscribe(_record)
    return health


def _report_worker_health(health, spec, worker, ok_signal: str) -> None:
    """Raise ``spec`` on the worker's ``error`` signal; resolve it on ``ok_signal``.

    **Call before ``worker.start()``.** A cross-thread signal emitted while nothing is
    connected is dropped, and the listeners fail exactly once, within milliseconds of
    starting (a UDP bind), long before the Dashboard exists to wire anything. Connecting
    after construction of the window would miss precisely the failures that never retry.

    A success signal whose payload says ``failed`` (a scheduled speed test that measured
    nothing) raises ``spec`` instead of resolving it (RULE-SURF1).
    """
    def _on_ok(*args, s=spec) -> None:
        if args and getattr(args[0], "failed", False) is True:
            health.report_failure(s, detail="The last run measured nothing.")
        else:
            health.report_ok(s.key)

    worker.error.connect(lambda msg, s=spec: health.report_failure(s, detail=str(msg)))
    getattr(worker, ok_signal).connect(_on_ok)


def _keep_schedule_across_restarts(name: str, worker) -> None:
    """Remember when a scheduled check last finished (read and written on its thread)."""
    from PyQt6.QtCore import QSettings
    key = f"schedule/{name}_last_run"
    worker.set_run_memory(
        lambda: QSettings("NetSentinel", "NetSentinel").value(key, 0.0, type=float),
        lambda ts: QSettings("NetSentinel", "NetSentinel").setValue(key, ts),
    )


def _switch_net_helper(settings) -> None:
    """`experimental/net_helper`: on Linux a small helper listens to the network, so that the window needs no
    root (RULE-EXP1). On in the packages, which bring the helper, and off from source. Nothing reads it on
    Windows and macOS."""
    from modules import net_helper
    from modules.utils import install_channel
    net_helper.set_enabled(settings.value("experimental/net_helper", install_channel() != "source", type=bool))


def _signal_quality_v2_on(settings) -> bool:
    """`experimental/signal_quality_v2`: on by default since v2.9.0 (owner decision
    2026-12-22). Storing False is the off switch for the old path until that is removed."""
    return settings.value("experimental/signal_quality_v2", True, type=bool)


def _wire_signal_quality(alerts, store, enabled: bool):
    """Set up the alert engine for signal_quality_v2. Returns the DeviceBaselines both
    availability monitors share, or None when it is off (the old path)."""
    if not enabled:
        return None
    from modules.availability_monitor import DEFAULT_DEGRADED_THRESHOLD
    from modules.device_baseline import DeviceBaselines
    from modules.evidence import DEFAULT_MIN_CONSECUTIVE
    # Who the app speaks about: device importance tiers.
    alerts.set_device_tier_provider(store.get_device_importance_tier)
    # How often: once per outage. HOST_DOWN was level-triggered — 1,637 firings against 164
    # resolutions, ~240 alerts for one overnight outage — and the same outage was reported a
    # second time under LOSS_THRESHOLD.
    alerts.set_availability_edge_trigger(DEFAULT_MIN_CONSECUTIVE)
    alerts.set_duplicate_outage_suppression(True)
    # Per-device normals for the monitors. Constructed once (ARCH RULE 2) and shared with the
    # worker rebuilt after each scan in ui/scan_wiring.py, so both use one cache.
    return DeviceBaselines(store, default_degraded_ms=DEFAULT_DEGRADED_THRESHOLD)


def _internet_availability_worker(store, sq_baselines):
    """The always-on AvailabilityWorker for the internet reachability targets.

    The hosts come from Settings → Monitoring → Probe Targets (8.8.8.8 / 1.1.1.1 by
    default), read once so the probed hosts and the jitter hosts cannot disagree.
    """
    from modules.availability_monitor import TargetConfig
    from modules.probe_reachability import router_answers
    from modules.probe_settings import load_probe_settings
    from workers.availability_worker import AvailabilityWorker
    hosts = list(load_probe_settings().availability_hosts)
    from workers.probe_check_worker import probe_reachability_hint_on
    evidence_fn = None
    if probe_reachability_hint_on():
        from modules.probe_reachability import internet_evidence as evidence_fn
    return AvailabilityWorker(
        store=store, interval_s=60,
        targets=[TargetConfig(h) for h in hosts],
        threshold_provider=(
            sq_baselines.degraded_threshold if sq_baselines else None
        ),
        confirm_down=sq_baselines is not None,
        # JITTER_HIGH's only data source. This worker monitors the internet probe
        # hosts and nothing else, so measuring jitter here is a few hosts' worth of
        # extra probes and gives the rule the internet-path stability signal it is
        # actually about. The LAN worker nominates the gateway alone, for the same
        # bounded reason (ui/scan_wiring.py).
        jitter_hosts=hosts,
        # Probe Targets audit B2: when every host fails, ask whether the internet
        # works anyway, so a target blocked on this network is not an outage.
        evidence_fn=evidence_fn,
        # The "Internet Down" alert: whose outage is it when every host fails?
        router_fn=router_answers,
    )


def _wire_probe_reachability(window, health, avail_worker):
    """Probe Targets audit B2: raise probes:target_unreachable when a target never
    answers while the internet demonstrably works; a Probe Targets save starts over.
    Returns the watch (None with the flag off); the caller keeps it alive.
    """
    from workers.probe_check_worker import probe_reachability_hint_on
    if not probe_reachability_hint_on():
        return None
    from modules.probe_reachability import ProbeReachabilityWatch
    watch = ProbeReachabilityWatch(health)
    avail_worker.cycle_done.connect(watch.on_cycle)
    window._settings_page.probe_settings_changed.connect(lambda _settings: watch.reset())
    window._probe_reachability_watch = watch
    return watch


def _apply_probe_settings(avail_worker, settings) -> None:
    """Point the internet availability worker at a just-saved Probe Targets profile.

    Same host list for targets and jitter, as at construction; takes effect next cycle.
    Keeps ``ui/dashboard.py::_dns_outage_hosts()`` (which reads the profile per sample)
    asking about the hosts that are actually probed (audit F1/A1).
    """
    from modules.availability_monitor import TargetConfig
    hosts = list(settings.availability_hosts)
    avail_worker.set_targets([TargetConfig(h) for h in hosts])
    avail_worker.set_jitter_hosts(hosts)


def _wire_probe_settings(window, avail_worker) -> None:
    """RULE-DW2: a Probe Targets save reaches every running consumer without a restart."""
    changed = window._settings_page.probe_settings_changed
    changed.connect(lambda settings: _apply_probe_settings(avail_worker, settings))
    changed.connect(window._refresh_mtr_target)
    changed.connect(window._offer_logger_restart)


def _report_syslog_port(health, worker) -> None:
    """S4.4e — raise ``listener:syslog_port`` when the receiver fell back to a random port.

    ``SyslogReceiver.open()`` tries 514, then ``FALLBACK_PORT``, then port 0 — which always
    binds, so a taken 514 never reaches ``error``. 5140 is the designed fallback and is not
    raised. **Call before ``worker.start()``**, for the same dropped-signal reason as
    ``_report_worker_health``.
    """
    from modules.app_health_catalogue import SYSLOG_RANDOM_PORT
    from modules.syslog_receiver import FALLBACK_PORT, SYSLOG_PORT

    def _on_bound(port: int) -> None:
        if port in (SYSLOG_PORT, FALLBACK_PORT):
            health.report_ok(SYSLOG_RANDOM_PORT.key)
        else:
            health.report_failure(SYSLOG_RANDOM_PORT, detail=f"Listening on UDP {port}")

    worker.bound.connect(_on_bound)


def _seed_listener_pages(window, health, syslog_worker, snmp_trap_worker) -> None:
    """S4.4b — give the syslog and SNMP pages what their dropped startup signals carried.

    ``_wire_logging`` connects the pages seconds after both receivers started, and a
    cross-thread signal emitted before ``connect()`` is dropped: a bind failure never
    reached the page, and neither did "Listening on UDP :N". The registry was connected
    before ``start()`` and still holds the failure; the worker still knows its port.
    Called after ``_wire_logging``, so anything emitted from here on arrives normally.
    """
    from modules.app_health_catalogue import SNMP_TRAP_RECEIVER, SYSLOG_RECEIVER

    for spec, worker, page in (
        (SYSLOG_RECEIVER, syslog_worker, window._syslog_page),
        (SNMP_TRAP_RECEIVER, snmp_trap_worker, window._snmp_trap_page),
    ):
        cond = health.get(spec.key)
        if cond is not None and cond.resolved_at is None:
            page.on_error(cond.detail)
        elif worker.listen_port:
            page.on_status(f"Listening on UDP :{worker.listen_port}")


def _wire_app_health(window, health, mqtt_page) -> None:
    """Hand the Dashboard the registry, wire the one UI-owned producer, draw the surface.

    Every other existing error surface — page labels, the scan registry — is untouched;
    the strip is additive to them (S3.3). G6's one-time status-bar note is the exception:
    the strip replaced it outright in S10.2. The REST API worker and the notification
    router report to the registry themselves, because they hold the exception and the
    delivery streak respectively.
    """
    from modules.app_health_catalogue import MQTT_PASSWORD

    window._app_health = health  # read by ui/tabs.py::_watch_rest_api_worker
    mqtt_page.secret_persisted.connect(
        lambda saved: health.report_ok(MQTT_PASSWORD.key) if saved
        else health.report_failure(MQTT_PASSWORD)
    )
    # S4.1 — Home strip + tray dot. Unconditional since S10.2 (RULE-EXP1 gate retired).
    from ui.app_health_bridge import attach_surface
    attach_surface(window, health)


def _wire_cross_page(window):
    window._threat_intel_page.entries_updated.connect(window._geo_map_page.set_threat_entries)
    # ThreatIntelPage loads its local cache synchronously in __init__, which runs
    # (and fires entries_updated) before this connection exists — seed the map
    # once with whatever it already loaded so startup data isn't silently dropped.
    if window._threat_intel_page._threat_entries:
        window._geo_map_page.set_threat_entries(window._threat_intel_page._threat_entries)
    window._hardware_integration_page.plugin_page_added.connect(window._home_page.on_hardware_added)
    window._home_page._freshness_strip.navigate_to.connect(window._nav_rail_go_to)

    def _on_threat_intel_scan_complete() -> None:
        if getattr(window, "_pending_security_tools", []):
            window._advance_security_audit()
        window._nav_set_scan_state("Threat Intel", "fresh")

    def _on_threat_intel_scan_error(msg: str) -> None:
        window._nav_set_scan_state("Threat Intel", "error", error=msg)

    def _on_threat_intel_scan_not_testable(msg: str) -> None:
        # A not_testable result is a completed operation with an honest
        # coverage caveat, not a stuck/erroring one — advance the audit queue
        # the same way _on_threat_intel_scan_complete does.
        if getattr(window, "_pending_security_tools", []):
            window._advance_security_audit()
        window._nav_set_scan_state("Threat Intel", "not_testable", error=msg)

    window._threat_intel_page.scan_started.connect(
        lambda: window._nav_set_scan_state("Threat Intel", "running")
    )
    window._threat_intel_page.scan_complete.connect(_on_threat_intel_scan_complete)
    window._threat_intel_page.scan_error.connect(_on_threat_intel_scan_error)
    window._threat_intel_page.scan_not_testable.connect(_on_threat_intel_scan_not_testable)
    # Service Diagnostics' three registry transitions (running/fresh/error) all
    # live in ui/tabs.py, so one place owns the label. They used to be split:
    # this file wrote "fresh" with no verdict and, connecting later, overwrote
    # the verdict ui/tabs.py had just recorded.


def _wire_scan_ctas(window):
    window._network_doc_page.scan_requested.connect(window._start_full_scan)
    window._history_page.scan_requested.connect(window._start_full_scan)
    window._uptime_page.scan_requested.connect(window._start_full_scan)
    window._inventory_page.scan_requested.connect(window._start_full_scan)
    window._ha_page.scan_requested.connect(window._start_full_scan)
    window._service_page.scan_requested.connect(window._start_full_scan)
    window._speed_test_page.scan_requested.connect(window._start_full_scan)
    window._lab_mode_page.scan_requested.connect(window._start_full_scan)
    window._speed_test_page.speed_drop_detected.connect(window._on_speed_drop_detected)

    def _on_explore_protocol(proto_key: str) -> None:
        window._nav_rail_go_to("Protocol Visualizer")
        window._protocol_viz_page.select_protocol(proto_key)

    window._lab_mode_page.explore_protocol.connect(_on_explore_protocol)
    for _explainer_panel in (
        window._m1_explainer, window._m2_explainer,
        window._m3_explainer, window._m5_explainer,
        window._arp_explainer,
    ):
        _explainer_panel.explore_protocol.connect(_on_explore_protocol)
    window._trigger_page.scan_requested.connect(window._start_full_scan)
    window._diagnosis_page.scan_requested.connect(window._start_full_scan)
    window._cve_page.scan_requested.connect(window._start_full_scan)
    window._timeline_page.scan_requested.connect(window._start_full_scan)
    window._trend_page.scan_requested.connect(window._start_full_scan)


def _end_with_the_session(app, window) -> None:
    """Windows signs the user out or shuts down, or Setup updates the app: end now, and properly.

    A window that lives in the tray answers "close" by hiding. So Windows killed the app, the next
    start said "NetSentinel closed unexpectedly", and Setup waited 30 seconds for the files.
    """
    # commitDataRequest fires before WM_ENDSESSION; no unsafe MSG casting needed. The user can still
    # cancel the shutdown then, so this only saves.
    def _on_commit_data(manager) -> None:
        window._save_window_state()
        manager.release()
    app.commitDataRequest.connect(_on_commit_data)
    # Qt sends this for WM_ENDSESSION. Nothing else in the app does: every other way to quit ends
    # the process in Dashboard.closeEvent().
    app.aboutToQuit.connect(window._quit_app)


def main():
    # Bound the oversized logs FIRST (A4): _ensure_std_streams() below binds
    # netsentinel_stderr.log for the life of the process, and Windows cannot rename
    # a file that is open — rotating after it would skip that log every time.
    # netsentinel_crash.log is deliberately exempt; see modules/log_rotation.py.
    from modules.log_rotation import rotate_logs as _rotate_logs
    _rotate_logs()

    # Guard sys.stderr/stdout being None in windowed PyInstaller builds
    _ensure_std_streams()

    # ── The formatted application log (D4) ────────────────────────────────────
    # After rotation (Windows cannot rename an open file) and after the stderr guard
    # above, so that the one failure this cannot report into the app log -- not being
    # able to open it -- still reaches netsentinel_stderr.log in a windowed build.
    # Until this runs, a log.warning falls through to logging.lastResort and lands as a
    # bare message with no timestamp, level or logger, and log.info/debug are dropped.
    # Lives in modules/ so cli.py and svc.py -- separate PyInstaller entry points that
    # never import app.py -- get the same record (RULE-WIN26 placement).
    from modules.app_logging import configure as _configure_app_log
    from modules.version import APP_VERSION as _APP_VERSION

    _configure_app_log(_APP_VERSION)

    from modules.https_trust import trust_public_roots
    trust_public_roots()        # before the first download (RULE-NET3)

    _check_python_version()
    _check_pyqt()

    # Suppress non-fatal matplotlib "Tight layout not applied" UserWarning that
    # fires when a chart widget is too small to fit axis decorations. This is a
    # rendering heuristic failure, not a data problem — the chart still draws.
    import warnings as _warnings
    _warnings.filterwarnings(
        "ignore", "Tight layout not applied", UserWarning, "matplotlib"
    )

    # ── Crash hardening ───────────────────────────────────────────────────────
    # faulthandler (native SEH faults), sys.excepthook (main thread + PyQt worker
    # escapes) and threading.excepthook (plain threads, which nothing covered before).
    # Lives in modules/crash_net.py so cli.py and svc.py -- separate PyInstaller entry
    # points that never import app.py -- install the same net; both were previously
    # silent in the field, svc.py unattended as a Windows service.
    #
    # A notifier is passed rather than crash_net calling the dialog directly:
    # modules/ must not import PyQt (ARCH RULE 1), and _fatal owns the RULE-WIN20
    # thread-affinity check that stops a worker-thread exception building a QWidget.
    # _crash_notifier, not _fatal: crash_net's contract is
    # on_unhandled(title, traceback_text), and _fatal's second argument is the
    # plain-English body the user reads, so the traceback has to be routed into
    # `details` or it lands back in the dialog's main text (RULE-A2).
    from modules.crash_net import install as _install_crash_net

    _install_crash_net(on_unhandled=_crash_notifier)
    # ─────────────────────────────────────────────────────────────────────────

    # ── Single instance guard (RULE-WIN16) ──────────────────────────────────
    # A named OS mutex is the atomic gate — CreateMutexW resolves "who got
    # here first" with no client/server race, unlike the QLocalServer
    # probe-then-listen dance further below (which only handles "bring the
    # existing window to front" once this process already knows it won).
    # A losing process never builds a real QApplication — no splash, no
    # stylesheet, no DB init — so a duplicate launch (e.g. impatient repeat
    # clicks during a slow MSIX/Store cold start) exits almost instantly
    # instead of becoming a second fully-running instance.
    _INSTANCE_KEY = "NetSentinel_SingleInstance_v1"
    from modules.single_instance import acquire_instance_mutex, server_name
    _is_first_instance, _instance_mutex_handle = acquire_instance_mutex(_INSTANCE_KEY)
    _INSTANCE_DOOR = server_name(_INSTANCE_KEY)
    if not _is_first_instance:
        from PyQt6.QtCore import QCoreApplication
        from PyQt6.QtNetwork import QLocalSocket
        _signal_app = QCoreApplication(sys.argv)
        for _attempt in range(5):
            _probe = QLocalSocket()
            _probe.connectToServer(_INSTANCE_DOOR)
            if _probe.waitForConnected(300):
                _probe.write(b"SHOW")
                _probe.flush()
                _probe.waitForBytesWritten(300)
                _probe.disconnectFromServer()
                break
            _probe.abort()
            _signal_app.processEvents()
            # A failed connect returns almost immediately (no pipe to find
            # yet) rather than blocking out waitForConnected's own timeout —
            # sleep for real so the winning instance gets actual wall-clock
            # time to reach its own listen() call before we give up.
            time.sleep(0.2)
        sys.exit(0)
    # ─────────────────────────────────────────────────────────────────────────

    from PyQt6.QtWidgets import QApplication, QSplashScreen
    from PyQt6.QtGui import QIcon, QPixmap, QPainter, QColor, QFont
    from PyQt6.QtCore import Qt, QSettings, qInstallMessageHandler, QRect

    qInstallMessageHandler(_qt_message_handler)

    # Enable high-DPI
    os.environ.setdefault("QT_AUTO_SCREEN_SCALE_FACTOR", "1")

    # Tell Windows to use NetSentinel's icon in the taskbar instead of Python's.
    # Must be called before QApplication is created.
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "netsentinel.netsentinel.1"
        )
    except Exception:
        pass  # non-Windows or ctypes unavailable — AppUserModelID is cosmetic only

    # Required for QtWebEngineWidgets (Interactive Network Map).  Must be set
    # before QApplication is created — Qt rejects lazy WebEngine imports otherwise.
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("NetSentinel")
    app.setApplicationVersion("2.9.5")
    from modules.app_paths import menu_entry
    from ui.app_settings import places_in_file_windows
    app.setDesktopFileName(menu_entry())
    places_in_file_windows()
    from ui import linux_fonts
    linux_fonts.bring_along(app)

    # ── Session sentinel (A1) ─────────────────────────────────────────────────
    # Opens a record marked clean_exit=False; only ui/shutdown.py's hard_exit()
    # ever flips it. An OOM kill, a native FailFast or a hang-then-kill leaves it
    # untouched, which is the entire signal — none of those produce a traceback or
    # a faulthandler entry, and they were the Store's 8 memory failures + 5 hangs.
    #
    # Placed AFTER the single-instance mutex gate above (RULE-WIN16), never before:
    # a losing duplicate launch exits without building a GUI, and a record written
    # ahead of that gate would leave a phantom "unclean exit" behind on every
    # impatient double-click — turning the case the mutex exists to handle into a
    # false crash report. Reading the version off the QApplication rather than a
    # literal keeps this off bump_version.py's list of things that can rot.
    from modules.session_record import begin_session as _begin_session

    _begin_session(app_version=app.applicationVersion())
    # ─────────────────────────────────────────────────────────────────────────

    _start_minimised = "--minimised" in sys.argv
    _startup_logger  = "--startup-logger" in sys.argv
    if _startup_logger:
        _start_minimised = True
    if not _start_minimised:
        # Store builds' uap5:StartupTask has no Arguments attribute, so the
        # Store path structurally cannot pass --startup-logger — this
        # QSettings key is the only way to express "start minimised" there,
        # and it doubles as a user-facing, discoverable equivalent to the
        # undocumented CLI flag for winget/portable installs too.
        _start_minimised = QSettings("NetSentinel", "NetSentinel").value(
            "startup/start_minimised", False, type=bool)

    # ── Window-flash trace (diagnostic) ───────────────────────────────────────
    # Run with `python app.py --trace-windows` to log every top-level widget that
    # becomes visible. A parentless widget briefly shown before it is added to a
    # layout appears here as its own top-level window with native chrome — that is
    # the "small second window flashing at startup" symptom (RULE-WIN7). The log
    # is written to %LOCALAPPDATA%\NetSentinel\window_trace.log and echoed to
    # stderr. This filter is inert unless the flag is present.
    if "--trace-windows" in sys.argv:
        from PyQt6.QtCore import QObject, QEvent
        from modules.utils import get_app_data_dir as _gad_trace

        # Route the trace to a logging.FileHandler rather than a bare open() kept
        # alive for the process lifetime: the handler owns the file object and
        # closes it via logging.shutdown() at interpreter exit, so there is no
        # dangling never-closed file descriptor (CodeQL py/file-not-closed).
        import logging as _trace_logging

        _trace_path = os.path.join(str(_gad_trace()), "window_trace.log")
        _trace_logger = _trace_logging.getLogger("netsentinel.window_trace")
        _trace_logger.setLevel(_trace_logging.INFO)
        _trace_logger.propagate = False
        if not _trace_logger.handlers:
            try:
                _trace_h = _trace_logging.FileHandler(
                    _trace_path, mode="a", encoding="utf-8"
                )
                _trace_h.setFormatter(_trace_logging.Formatter("%(message)s"))
                _trace_logger.addHandler(_trace_h)
            except Exception:
                pass  # file handler is optional — stderr echo below still works

        def _trace(line: str) -> None:
            try:
                _trace_logger.info(line)
            except Exception:
                pass  # tracing must never crash the app
            try:
                sys.stderr.write(line + "\n")
            except Exception:
                pass  # stderr may be unavailable in a frozen build

        class _WindowShowTracer(QObject):
            def eventFilter(self, obj, event):
                try:
                    if event.type() == QEvent.Type.Show:
                        from PyQt6.QtWidgets import QWidget
                        if isinstance(obj, QWidget) and obj.isWindow():
                            cls = type(obj).__name__
                            name = obj.objectName() or "<no objectName>"
                            sz = obj.size()
                            flags = int(obj.windowFlags())
                            parent = obj.parent()
                            pcls = type(parent).__name__ if parent is not None else "None"
                            import time as _t
                            _trace(
                                f"[{_t.strftime('%H:%M:%S')}] TOP-LEVEL SHOW  "
                                f"class={cls}  objectName={name!r}  "
                                f"size={sz.width()}x{sz.height()}  "
                                f"parent={pcls}  flags=0x{flags:08x}  "
                                f"title={obj.windowTitle()!r}"
                            )
                except Exception:
                    pass  # tracing must never crash the app
                return False

        _win_tracer = _WindowShowTracer()
        app.installEventFilter(_win_tracer)
        app._win_tracer = _win_tracer  # keep a ref alive for the app lifetime

        # Synchronous hook: capture the exact construction/callsite where a
        # still-parentless top-level widget is made visible. The event filter
        # above sees the Show *event* (dispatched later inside the event loop,
        # so its Python stack is just processEvents). Wrapping setVisible/show
        # gives the real callsite — the file:line that must be reordered.
        import traceback as _tb
        from PyQt6.QtWidgets import QWidget as _QWidgetT

        _orig_set_visible = _QWidgetT.setVisible
        _orig_show = _QWidgetT.show

        def _log_parentless(w, how):
            try:
                if w.isWindow() and w.parent() is None:
                    cls = type(w).__name__
                    stack = "".join(_tb.format_stack(limit=12)[:-1])
                    _trace(
                        f"--- parentless {how} on top-level {cls} "
                        f"(objectName={w.objectName()!r}) ---\n{stack}"
                    )
            except Exception:
                pass  # tracing must never crash the app

        def _traced_set_visible(self, visible):
            if visible:
                _log_parentless(self, "setVisible(True)")
            return _orig_set_visible(self, visible)

        def _traced_show(self):
            _log_parentless(self, "show()")
            return _orig_show(self)

        _QWidgetT.setVisible = _traced_set_visible
        _QWidgetT.show = _traced_show

        _trace(f"=== window trace started (pid={os.getpid()}) → {_trace_path} ===")

    # ── Splash screen ─────────────────────────────────────────────────────────
    # PERF-1: splash screen with progress messages.
    # 800×500 canvas with the 480×280 design centred inside it — covers the
    # area around the content card so small amounts of background bleed are hidden.
    from ui.styles import (  # noqa: E402
        SPLASH_BG, SPLASH_TITLE_FG, SPLASH_SUBTITLE_FG,
        SPLASH_VERSION_FG, SPLASH_MSG_FG,
    )
    from ui.uia_warmup import warm_up_uia_provider  # noqa: E402
    _SPLASH_W, _SPLASH_H = 480, 280          # logical size of the centred card
    _CANVAS_W, _CANVAS_H = 800, 500         # outer canvas (covers extra area)
    _SOX = (_CANVAS_W - _SPLASH_W) // 2     # card x-offset on the canvas
    _SOY = (_CANVAS_H - _SPLASH_H) // 2     # card y-offset on the canvas

    _splash_base = QPixmap(_CANVAS_W, _CANVAS_H)
    _splash_base.fill(QColor(SPLASH_BG))
    _spp = QPainter(_splash_base)
    _spp.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    # Title
    _spp.setPen(QColor(SPLASH_TITLE_FG))
    _spp.setFont(QFont("Segoe UI", 28, QFont.Weight.Bold))
    _spp.drawText(QRect(_SOX, _SOY + 60, _SPLASH_W, 55), Qt.AlignmentFlag.AlignCenter, "NetSentinel")
    # Subtitle
    _spp.setPen(QColor(SPLASH_SUBTITLE_FG))
    _spp.setFont(QFont("Segoe UI", 11))
    _spp.drawText(QRect(_SOX, _SOY + 120, _SPLASH_W, 30), Qt.AlignmentFlag.AlignCenter,
                  "Network Security Scanner")
    # Version
    _spp.setPen(QColor(SPLASH_VERSION_FG))
    _spp.setFont(QFont("Segoe UI", 9))
    _spp.drawText(QRect(_SOX, _SOY + 250, _SPLASH_W, 22), Qt.AlignmentFlag.AlignCenter, "v2.9.5")
    _spp.end()

    _splash = QSplashScreen(_splash_base, Qt.WindowType.WindowStaysOnTopHint)
    if not _start_minimised:
        # RULE-WIN10: initialise UIAutomationCore here, on this thread, while no
        # UIA client is connected yet. The first WM_GETOBJECT the process ever
        # answers would otherwise trigger that one-time init from inside an
        # input-synchronous SendMessage, where COM refuses the CoCreateInstance it
        # needs (0x8001010d). The splash is the cheapest window to warm on — its
        # accessible tree is two nodes, where the Dashboard's spans ~60 pages.
        # BEFORE show(): a client already polling the desktop sends WM_GETOBJECT as
        # soon as the splash is visible, and show() pumps it
        # (docs/spikes/splash-uia-warmup-before-show.md).
        warm_up_uia_provider(int(_splash.winId()))
        _splash.show()
        app.processEvents()

    def _splash_msg(msg: str, process_events: bool = True) -> None:
        """Overlay a progress message on the splash without redrawing the base."""
        _px = _splash_base.copy()
        _p = QPainter(_px)
        _p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        # Clear previous message area (positioned relative to the centred card)
        _p.fillRect(QRect(_SOX, _SOY + 175, _SPLASH_W, 28), QColor(SPLASH_BG))
        _p.setPen(QColor(SPLASH_MSG_FG))
        _p.setFont(QFont("Segoe UI", 9))
        _p.drawText(QRect(_SOX, _SOY + 177, _SPLASH_W, 24), Qt.AlignmentFlag.AlignCenter, msg)
        _p.end()
        _splash.setPixmap(_px)
        if process_events:
            app.processEvents()
    # ─────────────────────────────────────────────────────────────────────────
    app.setOrganizationName("netsentinel")

    # Apply QMenu/QToolTip rules at application level so top-level (parentless)
    # menus are styled — widget-level stylesheets do not reach separate windows.
    # RULE-STARTUP2: the splash is already showing by this point (:1085) — an
    # app-level setStyleSheet() re-polishes every top-level widget including it,
    # so wrap in _suspend_repaints() even though today's QMenu/QToolTip-only QSS
    # has no selector matching QSplashScreen (a future edit to get_app_qss()
    # could add one without anyone noticing this call site).
    from ui.styles import get_app_qss, _suspend_repaints
    with _suspend_repaints():
        app.setStyleSheet(get_app_qss())

    # ── Single instance guard (RULE-WIN16), continued ───────────────────────
    # The mutex acquired earlier in main() already proves this process is
    # the sole winner — no probe/race needed here. This QLocalServer exists
    # only so a future duplicate launch can ask this instance to come to
    # the front; it is no longer what decides whether a duplicate is
    # allowed to run.
    from PyQt6.QtNetwork import QLocalServer
    QLocalServer.removeServer(_INSTANCE_DOOR)  # no-op on Windows; elsewhere what a killed one left
    _instance_server = QLocalServer()
    if not _instance_server.listen(_INSTANCE_DOOR):
        # The mutex already guarantees we are the only instance; a failure
        # here only means a future duplicate can't be signalled to raise
        # this window — log it, but there is nothing unsafe about continuing.
        # Aliased, like every other in-function logging import in this file: a
        # bare `import logging` here would make the name local to ALL of main(),
        # so the re-enrichment log further down raised UnboundLocalError on the
        # (normal) path where listen() succeeds -- silently, inside its own
        # `except Exception: pass`. RULE-LINT7.
        import logging as _instance_logging
        _instance_logging.getLogger("netsentinel").warning(
            "Single-instance QLocalServer failed to listen: %s",
            _instance_server.errorString(),
        )
        _instance_server = None
    # Keep the mutex handle reachable for the process lifetime (never
    # closed) — attaching it to `app` mirrors the existing `_win_tracer`
    # keep-alive pattern above. Windows releases the mutex automatically on
    # exit, including a crash, which is the desired self-healing behaviour.
    app._instance_mutex_handle = _instance_mutex_handle

    def _somebody_knocked() -> bool:
        return _instance_server is not None and _instance_server.hasPendingConnections()

    _without_tray = False
    if _start_minimised and sys.platform.startswith("linux"):
        from ui.system_tray import wait_for_tray
        _without_tray = not wait_for_tray(until=_somebody_knocked)
    # ─────────────────────────────────────────────────────────────────────────

    # App icon (bundled as icon.ico / icon.png if present)
    from pathlib import Path
    import sys as _sys
    if getattr(_sys, "frozen", False):
        base = Path(_sys._MEIPASS)  # type: ignore[attr-defined]
    else:
        base = Path(__file__).parent

    for ico in (
        "NetSentinel.ico",
        "assets/icons/NetSentinel.ico",
        "icon.ico",
        "icon.png",
    ):
        ico_path = base / ico
        if ico_path.exists():
            app.setWindowIcon(QIcon(str(ico_path)))
            break

    _splash_msg("Initialising database…")
    from modules.metric_store import MetricStore
    from modules.alert_engine import AlertEngine
    from workers.cert_worker import CertWorker
    from workers.service_worker import ServiceWorker as SvcWorker
    from workers.report_scheduler_worker import ReportSchedulerWorker
    from workers.snmp_trap_worker import SnmpTrapWorker
    from workers.syslog_worker import SyslogWorker
    from workers.rest_api_worker import RestApiWorker
    from workers.passive_observer_worker import PassiveObserverWorker
    from workers.health_worker import HealthWorker

    # prune_on_init=False: prune_worker (started below) runs the identical
    # prune_old_data() off-thread immediately at startup — running it a second
    # time synchronously here was duplicated main-thread startup cost.
    store  = MetricStore(prune_on_init=False)   # uses default portable path

    # Heal device rows written by an earlier build. Every classifier / vendor /
    # MAC-registry fix only affects what is written NEXT, so without this the
    # install that needed the fix keeps the wrong label until something happens
    # to rewrite that row. Runs once per generation marker and never touches
    # a user override — see modules/device_reenrichment.py.
    # The RULE-ID2 repair runs first, once per database, so a re-enrichment
    # pass on the same startup sees the reverted row rather than the bad label.
    try:
        from modules.device_reenrichment import repair_passive_gateway_labels
        _gw_fix = repair_passive_gateway_labels(store)
        if _gw_fix.repaired:
            import logging as _gw_fix_logging
            _gw_fix_logging.getLogger("netsentinel").info(
                "RULE-ID2 repair: reverted %d passive 'Router / Gateway' labels: %s",
                len(_gw_fix.repaired), ", ".join(_gw_fix.repaired),
            )
    except Exception:
        # non-fatal — a data-healing pass must never block startup
        import logging as _gw_fix_err_logging
        _gw_fix_err_logging.getLogger("netsentinel").debug(
            "RULE-ID2 repair failed", exc_info=True)
    # Runs on ReenrichWorker, not here (R5 item 2, RULE 4): with online vendor lookups
    # on, every MAC that misses the local table is a blocking HTTP call (5 s timeout,
    # 1.2 s spacing). The settings are read here, on the GUI thread; the job polls
    # should_stop between rows so closing the app ends it (registered below).
    _reenrich_worker = None
    try:
        from modules.device_reenrichment import reenrich_known_devices
        from ui.scan_settings import online_vendor_lookup_enabled
        from workers.reenrich_worker import ReenrichWorker
        # Same helper as the scan path (ui/scan_wiring.py).
        _re_online = online_vendor_lookup_enabled()

        def _reenrich_job(should_stop):
            from modules.device_stability import recompute_roles as _recompute_roles
            _re = reenrich_known_devices(
                store, allow_online=_re_online,
                should_stop=should_stop,
            )
            if _re.corrected_macs:
                # Role and importance decide who gets alerts, and follow from the vendor.
                _recompute_roles(store, only=_re.corrected_macs)
                store.refresh_importance_tiers()
            return _re

        def _on_reenrich_done(_re):
            if _re.ran and (_re.vendors_corrected or _re.types_corrected):
                import logging as _re_logging
                _re_logging.getLogger("netsentinel").info(
                    "device re-enrichment: %d rows, %d vendors and %d types corrected",
                    _re.rows_examined, _re.vendors_corrected, _re.types_corrected,
                )

        def _on_reenrich_error(msg):
            import logging as _re_err_logging
            _re_err_logging.getLogger("netsentinel").warning(
                "device re-enrichment failed (it runs again next startup): %s", msg)

        _reenrich_worker = ReenrichWorker(_reenrich_job)
        _reenrich_worker.result_ready.connect(_on_reenrich_done)
        _reenrich_worker.error.connect(_on_reenrich_error)
        _reenrich_worker.start()
    except Exception:
        # non-fatal — a data-healing pass must never block startup
        import logging as _re_start_logging
        _re_start_logging.getLogger("netsentinel").debug(
            "device re-enrichment did not start", exc_info=True)

    alerts = AlertEngine(store=store)
    alerts.set_warmup_period(10)     # suppress boot-time alert noise for 10 s

    # Restore user-configured rule enabled states from QSettings.
    # All rules default to disabled (opt-in); missing key → treat as disabled.
    from modules.alert_engine import rule_settings_key as _rk
    from modules.alert_suppressor import default_enabled as _rule_default
    _rule_qs = QSettings("NetSentinel", "NetSentinel")
    # Alert model v3 (RULE-ALERT3) — default ON; the legacy path stays for one
    # release behind the flag (RULE-EXP1). The saved switches were flipped by
    # the chaos harness driving the real Notifications page, so they are reset
    # to the new defaults once (decision D3) — before the rules read them.
    _alert_model_v3 = _rule_qs.value("experimental/alert_model_v3", True, type=bool)
    if _alert_model_v3:
        from modules.alert_suppressor import reset_rule_switches_once as _reset_switches
        if _reset_switches(_rule_qs.value, _rule_qs.setValue, _rule_qs.remove):
            logging.getLogger("netsentinel").info(
                "alert model v3: saved alert rule switches reset to the defaults (one time)"
            )
    _rules = alerts.get_rules()
    for _r in _rules:
        _r.enabled = _rule_qs.value(
            _rk(_r.name), _rule_default(_r.name), type=bool
        )

    # V6 Sprint 5.4 — global alert-fatigue guardrail. Scales every rule's
    # noise-relevant thresholds by the user's chosen sensitivity; default
    # "balanced" leaves the shipped defaults unchanged.
    from modules.alert_sensitivity import apply_sensitivity, DEFAULT_SENSITIVITY
    _sensitivity = _rule_qs.value("alerts/sensitivity", DEFAULT_SENSITIVITY, type=str)
    apply_sensitivity(_rules, _sensitivity)

    alerts.set_rules(_rules)

    # Acknowledgement holds — an acked but still-ongoing condition must not
    # re-alert on its 5-minute cooldown. The engine's hold map is in-memory,
    # so re-seed it from the persisted acks (windowed on acked_ts, so acks of
    # old alerts still count) or a restart would unmute the whole backlog.
    from modules.alert_types import DEFAULT_ACK_HOLD_SECONDS as _ACK_HOLD_DEFAULT
    _ack_hold_h = _rule_qs.value(
        "alerts/ack_hold_hours", _ACK_HOLD_DEFAULT // 3600, type=int
    )
    alerts.set_ack_hold_seconds(int(_ack_hold_h) * 3600)
    try:
        alerts.load_ack_holds(
            store.get_recent_acks(int(time.time()) - max(int(_ack_hold_h), 1) * 3600)
        )
    except Exception:
        pass  # non-fatal — holds simply start empty this session

    # Signal Quality Phase 6 — cooldown dedup across restarts, the same defect
    # one level down. _last_fired is in-memory too, so a still-true condition
    # re-announced itself on every launch regardless of its cooldown. Windowed
    # on the longest cooldown any built-in rule uses (86400 s, Cert Expiring),
    # so the seed stays bounded.
    try:
        alerts.load_last_fired(store.get_last_fired_by_rule_host(max_age_s=86400))
    except Exception:
        pass  # non-fatal — dedup simply starts empty this session

    # One notice per incident across restarts: a condition still open in
    # alert history stays a reminder-only incident instead of re-announcing
    # once its plain cooldown runs out (RULE-ALERT2).
    try:
        from modules.alert_types import INCIDENT_RULE_TYPES as _INCIDENT_TYPES
        from modules.scan_persistence import close_ended_network_outage
        close_ended_network_outage(store)
        alerts.load_open_incidents(store.get_open_incidents(_INCIDENT_TYPES))
    except Exception:
        logging.getLogger("netsentinel").debug(
            "open-incident seed failed — incidents start closed this session",
            exc_info=True,
        )

    from modules.notification_router import NotificationRouter
    notif_router = NotificationRouter()

    # S3 (D1, D3) — created before any producer starts; see _report_worker_health.
    app_health = _create_app_health()
    notif_router.set_app_health(app_health)
    from modules.app_health_catalogue import (
        MONITORS as _HEALTH_MONITORS,
        REPORT_SCHEDULER as _HEALTH_REPORTS,
        SCHEDULED_SPEED_TEST as _HEALTH_SPEEDTEST,
        SNMP_TRAP_RECEIVER as _HEALTH_SNMP,
        SYSLOG_RECEIVER as _HEALTH_SYSLOG,
    )

    alert_listeners: list = []   # filled once the window exists

    def _dispatch_alert(alert) -> None:
        notif_router.dispatch(alert)
        # Fan the same alert into Automation Hooks — the engine already
        # persists its own rule store and is safe to call from any thread.
        try:
            from modules.automation_hooks import (
                Trigger, automation_event_from_alert, get_engine,
            )
            trigger, event = automation_event_from_alert(alert)
            # Joined and left come straight from the scan (_forward_device_events).
            if trigger == Trigger.ALERT_FIRED.value:
                get_engine().evaluate(trigger, event)
        except Exception:
            pass  # non-fatal — automation dispatch must never block alert delivery
        for listener in alert_listeners:
            listener(alert)

    alerts.set_on_alert(_dispatch_alert)

    from modules.maintenance_window import MaintenanceWindowManager
    maint_manager = MaintenanceWindowManager()
    alerts.set_maintenance_checker(maint_manager.is_suppressed)
    alerts.set_alert_scope_checker(store.is_device_alert_in_scope)

    # ── Signal Quality Phase 2 — device importance tiers ─────────────────────
    # One-time role migration. The alert gate reads known_device.inferred_role,
    # and the pre-Phase-2 "10+ scans and a stable IP" catch-all wrote it wrong
    # for 9 of 30 rows on the reference network. Those values cannot self-heal:
    # update_device_stability() never clears a role, and a device that is never
    # seen again is never re-evaluated at all. Recomputes from stored columns
    # only — no network access — and runs once per install.
    #
    # Deliberately runs without RoleEvidence: net_info is not resolved this early
    # in startup, and fetching it here would put real work on the main thread for
    # no lasting gain. Inference falls back to the .1/.254 gateway heuristic, and
    # the first scan re-derives every present device's role with real evidence.
    _sq_settings = QSettings("NetSentinel", "NetSentinel")
    import logging as _sq_logging
    _sq_log = _sq_logging.getLogger("netsentinel.signal_quality")
    # Its own logger + FileHandler under get_app_data_dir(), with propagate=False —
    # a dedicated file, kept separate from the shared netsentinel_app.log that
    # modules/app_logging.py configures (same as ui/shutdown.py and ui/styles.py).
    # These lines are the only durable record of a migration that DELETES rows from
    # the user's device inventory, so they get a file nothing else writes to.
    try:
        from modules.utils import get_app_data_dir as _sq_dir
        if not _sq_log.handlers:
            _sq_h = _sq_logging.FileHandler(
                str(_sq_dir() / "netsentinel_signal_quality.log"),
                mode="a", encoding="utf-8",
            )
            _sq_h.setFormatter(_sq_logging.Formatter("%(asctime)s %(message)s"))
            _sq_log.addHandler(_sq_h)
            _sq_log.setLevel(_sq_logging.INFO)
            _sq_log.propagate = False
    except Exception:
        pass  # instrumentation is best-effort; must never block startup
    # Both run-once flags are scoped to the database they migrated, not just to
    # the user. QSettings is per-user but MetricStore._default_path() is per
    # install path, so a source run and the installed app use different
    # databases — with a bare key, whichever launched first marked the migration
    # done and the other skipped it permanently. See device_stability.migration_key().
    from modules.device_stability import migration_key as _sq_key
    _sq_db = store.get_db_path()
    _sq_roles_key = _sq_key("roles_recomputed_v2", _sq_db)
    _sq_purge_key = _sq_key("non_devices_purged_v1", _sq_db)
    if not _sq_settings.value(_sq_roles_key, False, type=bool):
        try:
            from modules.device_stability import recompute_roles
            _changed = recompute_roles(store)
            _sq_settings.setValue(_sq_roles_key, True)
            _sq_log.info(
                "recomputed inferred_role for %d device(s)", len(_changed)
            )
        except Exception as _exc:
            _sq_log.warning("role recompute skipped (%s)", _exc)

    # One-time purge of rows that are not endpoints at all. Runs AFTER the role
    # recompute above, deliberately: the recompute's device count is the number
    # verified against a byte-copy of the reference database, and purging first
    # would silently change it. Nothing in the tree deleted a known_device row
    # before this, so Phase 1 (stop writing multicast rows) and Phase 2 (stop
    # them holding a role) both left the SSDP group physically in the inventory.
    if not _sq_settings.value(_sq_purge_key, False, type=bool):
        try:
            from modules.device_stability import purge_non_devices
            _purged = purge_non_devices(store)
            _sq_settings.setValue(_sq_purge_key, True)
            _sq_log.info(
                "purged %d non-device row(s) from known_device%s",
                len(_purged),
                f": {', '.join(sorted(_purged))}" if _purged else "",
            )
        except Exception as _exc:
            _sq_log.warning("non-device purge skipped (%s)", _exc)

    # Signal Quality Phase 6 — materialise device_importance.Tier into
    # known_device.importance_tier so modules/relevance.py can rank a whole
    # claim list from one read instead of a query per row. Runs at startup as
    # well as per scan, so an inventory that is never rescanned still ranks.
    #
    # RECOMPUTED, never trusted: the migration re-derives every tier from the
    # live row. That is the same discipline recompute_roles() above applies for
    # the same reason — the stored values this model replaced were wrong for 8
    # of 13 devices, so a stored tier is a starting point for correction, never
    # an input to it. Unlike the two migrations above this is NOT run-once: it
    # is a cache refresh, and it must re-run whenever the rows move.
    try:
        _sq_tiers = store.refresh_importance_tiers()
        if _sq_tiers:
            _sq_log.info("refreshed importance tier for %d device(s)", _sq_tiers)
    except Exception as _exc:
        _sq_log.warning("importance tier refresh skipped (%s)", _exc)

    # Logged either way: the flag selects between two very different alert volumes (measured
    # 91.9/day off, 6.6/day on), and there is no UI for it (RULE-T6 needs an observable).
    _sq_v2 = _signal_quality_v2_on(_sq_settings)
    _sq_baselines = _wire_signal_quality(alerts, store, _sq_v2)
    _sq_log.info(
        "alert scope gate: importance tiers + edge-triggered availability (signal_quality_v2 ON)"
        if _sq_v2 else
        "alert scope gate: legacy inferred_role boolean (signal_quality_v2 OFF)"
    )

    # Sprint 5 — wire the previously-dead record_suppression() plumbing so
    # suppressed alerts actually appear in the maintenance suppression log.
    # AlertEngine only knows the window's label (from is_suppressed), not its
    # id, so we look the matching window up by label to pass a real window_id.
    def _record_alert_suppression(window_label, host, rule_name, severity, message):
        window_id = ""
        for _w in maint_manager.get_windows():
            if _w.label == window_label:
                window_id = _w.id
                break
        maint_manager.record_suppression(
            window_id, window_label, host, rule_name, severity, message
        )

    alerts.set_suppression_recorder(_record_alert_suppression)

    # Pre-warm tplinkrouterc6u on the main STA thread before any plugin workers
    # start.  tplinkrouterc6u.common.encryption uses Windows COM-based crypto;
    # importing it from a background QThread raises RPC_E_WRONG_THREAD (0x8001010d).
    # Importing here puts the module in sys.modules so the lazy import in
    # deco_client._ensure_client() becomes a no-op when called from the worker.
    try:
        import tplinkrouterc6u  # noqa: F401
    except ImportError:
        pass  # optional dep — not installed; Deco hardware plugin will surface the error gracefully

    _splash_msg("Starting background workers…")
    avail_worker = _internet_availability_worker(store, _sq_baselines)
    _report_worker_health(app_health, _HEALTH_MONITORS["Availability"], avail_worker, "cycle_done")
    avail_worker.start()

    cert_worker = CertWorker(store=store, interval_s=3600)
    _report_worker_health(app_health, _HEALTH_MONITORS["Certificate"], cert_worker, "check_done")
    cert_worker.start()

    svc_worker = SvcWorker(store=store, interval_s=60)
    _report_worker_health(app_health, _HEALTH_MONITORS["Service"], svc_worker, "check_done")
    svc_worker.start()

    from ui.pages.reports_page import stored_report_config
    report_worker = ReportSchedulerWorker(store=store, config=stored_report_config())
    _report_worker_health(app_health, _HEALTH_REPORTS, report_worker, "report_saved")
    report_worker.start()

    # The two receivers emit `status` only once their UDP socket is bound.
    snmp_trap_worker = SnmpTrapWorker()
    _report_worker_health(app_health, _HEALTH_SNMP, snmp_trap_worker, "status")
    snmp_trap_worker.start()

    syslog_worker = SyslogWorker()
    _report_worker_health(app_health, _HEALTH_SYSLOG, syslog_worker, "status")
    _report_syslog_port(app_health, syslog_worker)
    syslog_worker.start()

    passive_observer_worker = PassiveObserverWorker()
    _report_worker_health(
        app_health, _HEALTH_MONITORS["Passive Observer"], passive_observer_worker, "observation_ready"
    )
    passive_observer_worker.start()

    health_worker = HealthWorker(store=store)
    _report_worker_health(app_health, _HEALTH_MONITORS["Health"], health_worker, "result_ready")
    health_worker.start()

    # V6 Sprint 2 — TREND_FORECAST: hourly OLS ETA-to-threshold sweep. Pure DB
    # analysis (no new network probing), so it runs always-on like health_worker;
    # the TREND_FORECAST alert rule itself stays opt-in/disabled by default.
    from workers.proactive_probe_worker import ProactiveProbeWorker as _ProactiveProbeWorker
    from modules.trend_analyser import run_full_trend_report as _run_full_trend_report

    trend_worker = _ProactiveProbeWorker(
        probe=lambda: _run_full_trend_report(store),
        interval_s=3600,
    )
    _report_worker_health(app_health, _HEALTH_MONITORS["Trend Forecast"], trend_worker, "probe_done")
    trend_worker.start()

    # Stability Sprint 1 (G3): prune_old_data() previously only ran once, in
    # MetricStore.__init__ — an always-on session (app left running for weeks)
    # never pruned again. Runs daily, off the main thread, via the same
    # ProactiveProbeWorker pattern as trend_worker above.
    def _tidy_up() -> None:
        from modules.app_paths import remove_abandoned_copies
        remove_abandoned_copies()       # first: on a full disk it makes the room that pruning needs
        store.prune_old_data()

    prune_worker = _ProactiveProbeWorker(
        probe=_tidy_up,
        interval_s=24 * 3600,
    )
    prune_worker.start()

    # Sprint 3 — scheduled background speed tests. Opt-in, default off: bandwidth
    # consent is explicit and separate from notification consent (BASELINE_DROP
    # rule, enabled independently under Notifications).
    from workers.proactive_probe_worker import ProactiveProbeWorker
    from modules.scheduled_speed_test import run_scheduled_speed_test
    from modules.speed_tester import resolve_server_id

    _speedtest_qs = QSettings("NetSentinel", "NetSentinel")
    _speedtest_interval_h = int(_speedtest_qs.value("speedtest/scheduled_interval_hours", 6))

    def _run_scheduled_speed_test_with_preference():
        # Read fresh every run (not just once at wiring time) so a preference
        # change made while the app is running takes effect on the next
        # scheduled test, not only after a restart.
        qs = QSettings("NetSentinel", "NetSentinel")
        location = qs.value("speed_test/preferred_location", "", type=str) or None
        server_id = resolve_server_id(
            preferred_server_id=qs.value("speed_test/preferred_server_id", "", type=str) or None,
            preferred_location=location,
            should_stop=scheduled_speedtest_worker.is_stopping,
        )
        return run_scheduled_speed_test(store, server_id=server_id, preferred_location=location,
                                        should_stop=scheduled_speedtest_worker.is_stopping)

    scheduled_speedtest_worker = ProactiveProbeWorker(
        probe=_run_scheduled_speed_test_with_preference,
        interval_s=_speedtest_interval_h * 3600,
    )
    # Sprint 5 — respect maintenance windows / quiet hours for the "speedtest"
    # host key (same convention used by evaluate_baseline_metrics' cooldown key).
    scheduled_speedtest_worker.set_maintenance_checker(
        lambda: maint_manager.is_suppressed("speedtest") is not None
    )
    _report_worker_health(app_health, _HEALTH_SPEEDTEST, scheduled_speedtest_worker, "probe_done")

    # V6 Sprint 3 — scheduled security posture scans. Opt-in, default off
    # (BACKLOG-V6 guardrail: no new background network activity without an
    # explicit toggle) — enabled/started from the Security Overview
    # "Scheduled Posture Scans" card via posture_scheduling_changed below.
    from modules.port_sweep import run_nightly_port_sweep
    from modules.cve_recheck import run_cve_recheck
    from modules.exposure_watch import run_weekly_exposure_check

    _posture_qs = QSettings("NetSentinel", "NetSentinel")
    _switch_net_helper(_posture_qs)      # before the first check and before any page asks what it may do
    port_sweep_worker = ProactiveProbeWorker(
        # Checked between devices, so a close or "turn off" ends the sweep (R6).
        probe=lambda: run_nightly_port_sweep(store, should_stop=port_sweep_worker.is_stopping),
        interval_s=24 * 3600,
    )
    port_sweep_worker.set_maintenance_checker(
        lambda: maint_manager.is_suppressed("port_sweep") is not None
    )
    cve_recheck_worker = ProactiveProbeWorker(
        probe=lambda: run_cve_recheck(store),
        interval_s=12 * 3600,
    )
    cve_recheck_worker.set_maintenance_checker(
        lambda: maint_manager.is_suppressed("cve_recheck") is not None
    )
    exposure_watch_worker = ProactiveProbeWorker(
        probe=lambda: run_weekly_exposure_check(store),
        interval_s=7 * 24 * 3600,
    )
    exposure_watch_worker.set_maintenance_checker(
        lambda: maint_manager.is_suppressed("exposure_check") is not None
    )

    # V6 Sprint 4.1/4.2 — passive always-on guards. Gateway IP is looked up
    # fresh each cycle (cheap — a handful of syscalls) rather than cached,
    # since the background worker outlives any one scan and the gateway can
    # change (e.g. laptop moves networks).
    def _run_arp_watch_cycle() -> object:
        # The two watches import here: both are off by default.
        from modules.arp_watch import run_arp_watch_cycle
        from modules.utils_net import get_network_info
        gateway_ip = get_network_info().get("gateway")
        return run_arp_watch_cycle(gateway_ip=gateway_ip, duration=20)

    arp_watch_worker = ProactiveProbeWorker(
        probe=_run_arp_watch_cycle,
        interval_s=15 * 60,
    )
    arp_watch_worker.set_maintenance_checker(
        lambda: maint_manager.is_suppressed("arp_watch") is not None
    )

    def _run_dhcp_watch_cycle() -> object:
        from modules.dhcp_watch import run_dhcp_watch_cycle
        return run_dhcp_watch_cycle(duration=8)

    dhcp_watch_worker = ProactiveProbeWorker(
        probe=_run_dhcp_watch_cycle,
        interval_s=30 * 60,
    )
    dhcp_watch_worker.set_maintenance_checker(
        lambda: maint_manager.is_suppressed("dhcp_watch") is not None
    )

    _posture_workers = {
        "port_sweep": port_sweep_worker,
        "cve_recheck": cve_recheck_worker,
        "exposure_check": exposure_watch_worker,
        "arp_watch": arp_watch_worker,
        "dhcp_watch": dhcp_watch_worker,
    }
    # One class, eight probes: the shutdown log names a worker that outlives the
    # drain deadline by its objectName (ui/shutdown.py::worker_name).
    for _probe_name, _probe_worker in {
        "trend_forecast": trend_worker, "prune": prune_worker,
        "scheduled_speedtest": scheduled_speedtest_worker, **_posture_workers,
    }.items():
        _probe_worker.setObjectName(_probe_name)

    # A nightly or weekly check is due by the date it last ran, not at every start.
    for _probe_name, _probe_worker in {
        "scheduled_speedtest": scheduled_speedtest_worker, "port_sweep": port_sweep_worker,
        "cve_recheck": cve_recheck_worker, "exposure_check": exposure_watch_worker,
    }.items():
        _keep_schedule_across_restarts(_probe_name, _probe_worker)

    # REST API worker — only starts when user has enabled it in Settings
    _qs = QSettings("NetSentinel", "NetSentinel")
    rest_api_worker: RestApiWorker | None = None
    if _qs.value("rest_api/enabled", False, type=bool):
        _port     = int(_qs.value("rest_api/port", 8765))
        _external = _qs.value("rest_api/external", False, type=bool)
        _host     = "0.0.0.0" if _external else "127.0.0.1"
        rest_api_worker = RestApiWorker(store=store)
        rest_api_worker.set_bind(_host, _port)
        # Was print() — into a StringIO in the windowed build, so a failed bind reached
        # no one (F2-REST). The worker now raises the rest_api:serve condition itself.
        rest_api_worker.report_to(app_health)
        rest_api_worker.error.connect(
            lambda msg: logging.getLogger("netsentinel.rest_api").warning("REST API: %s", msg)
        )
        from modules.rest_api import get_or_create_api_key as _ensure_key
        _ensure_key()  # generate and persist key on first enable
        rest_api_worker.start()

    _splash_msg("Loading interface…")
    from ui.dashboard import Dashboard
    window = Dashboard(store=store, alert_engine=alerts, notif_router=notif_router,
                       maint_manager=maint_manager, start_minimised=_start_minimised)

    # Alert model v3 wiring — needs `window` for the gateway (_net_info) and the
    # mesh nodes (_mesh_units), both read live at evaluation time. The watch
    # scope wins over the importance-tier gate wired above.
    if _alert_model_v3:
        from modules.alert_suppressor import network_equipment_ids as _equipment_ids
        alerts.set_watch_scope(
            store.is_device_watched,
            lambda: _equipment_ids(getattr(window, "_net_info", None),
                                   getattr(window, "_mesh_units", None)),
        )
        alerts.set_class_model(True)
        # Device alerts name the device ("Living-room TV (192.168.68.51)").
        alerts.set_device_namer(store.get_device_display_name)
        # What counts as "went offline" on a normal home network (alert_engine_cycle.py).
        from modules.utils_net import on_same_network_as as _on_same_network
        # With signal_quality_v2 the monitor also waits for a second failed check, except at
        # its first check of a host; both count the same lost pings, so nothing waits twice.
        alerts.set_outage_confirmation(2)
        alerts.set_answer_history(
            lambda host: store.host_answered_since(host, int(time.time()) - 7 * 86400))
        alerts.set_handheld_checker(store.is_device_handheld)
        alerts.set_lan_check(_on_same_network)
        notif_router.set_class_delivery(True)
        _sq_log.info(
            "alert model v3 ON: device alerts for watched devices and known "
            "equipment only; pop-ups by class"
        )
    else:
        _sq_log.info("alert model v3 OFF: legacy alert scope and routing")

    # Register every always-on background worker with the Dashboard so that
    # closeEvent() stops them before its os._exit(0). These are created above as
    # locals; without registration nothing ever calls .stop() on them (the
    # post-app.exec() cleanup below is dead code — os._exit(0) fires first), so
    # raw-socket receivers could be mid recvfrom() during ExitProcess() teardown
    # -> STATUS_ACCESS_VIOLATION / hang. rest_api_worker may be None (guarded).
    for _bg_worker in (avail_worker, cert_worker, svc_worker, report_worker,
                       snmp_trap_worker, syslog_worker, passive_observer_worker,
                       health_worker, trend_worker, prune_worker,
                       scheduled_speedtest_worker, port_sweep_worker,
                       cve_recheck_worker, exposure_watch_worker,
                       arp_watch_worker, dhcp_watch_worker, rest_api_worker,
                       _reenrich_worker):
        window.register_external_worker(_bg_worker)

    # Signal Quality Phase 3b — ui/scan_wiring.py rebuilds the availability
    # worker with per-device targets after each scan; it reads this to keep the
    # same baseline cache rather than starting a cold one every scan.
    window._device_baselines = _sq_baselines

    _wire_logging(window, passive_observer_worker, snmp_trap_worker, syslog_worker)
    _wire_notifications(window, alerts, notif_router, maint_manager, report_worker)
    # Every alert goes to MQTT, not only the new-device ones. A signal: any thread can alert.
    alert_listeners.append(lambda a: None if a.is_resolution else window._mqtt_page.alert_fired.emit(
        a.severity, a.message, a.host or ""))
    _wire_monitoring(window, avail_worker, cert_worker, svc_worker, alerts, notif_router, store)
    _wire_probe_settings(window, avail_worker)
    _wire_probe_reachability(window, app_health, avail_worker)
    _wire_cross_page(window)
    _wire_scan_ctas(window)
    _wire_speedtest_scheduling(window, scheduled_speedtest_worker, alerts, store, app_health)
    if _speedtest_qs.value("speedtest/scheduled_enabled", False, type=bool):
        scheduled_speedtest_worker.start()
    _wire_trend_forecast(window, trend_worker, alerts, store)
    # Error-surfacing S4: the Home app-health strip carries every monitor failure.
    # Unconditional since S10.2 — the RULE-EXP1 flag came off after the S4.5 live look.
    _wire_monitor_error_surface(window, {
        "Availability":     avail_worker,
        "Certificate":      cert_worker,
        "Service":          svc_worker,
        "Health":           health_worker,
        "Passive Observer": passive_observer_worker,
        "Trend Forecast":   trend_worker,
    })
    _wire_app_health(window, app_health, window._mqtt_page)
    _seed_listener_pages(window, app_health, syslog_worker, snmp_trap_worker)

    # V6 Sprint 3.1/3.3/3.5, 3.2/3.5, 3.4/3.5 — scheduled posture scans.
    # Each starts only if its Security Overview toggle was already on at
    # launch; the toggle's posture_scheduling_changed signal starts/stops
    # the matching worker for the rest of the session.
    _wire_port_sweep(window, port_sweep_worker, alerts, store, cert_worker)
    _wire_cve_recheck(window, cve_recheck_worker, alerts, store)
    _wire_exposure_watch(window, exposure_watch_worker, alerts, store)
    _wire_arp_identity_context(alerts, store)
    _wire_arp_watch(window, arp_watch_worker, alerts, store)
    _wire_dhcp_watch(window, dhcp_watch_worker, alerts, store)

    def _on_posture_scheduling_changed(key: str, enabled: bool) -> None:
        posture_worker = _posture_workers.get(key)
        if posture_worker is None:
            return
        if enabled and not posture_worker.isRunning():
            posture_worker.start()
        elif not enabled and posture_worker.isRunning():
            posture_worker.stop()
            posture_worker.wait(3000)

    window._security_overview_page.posture_scheduling_changed.connect(_on_posture_scheduling_changed)
    window._security_overview_page.alert_acknowledged.connect(window._refresh_section_badges)
    for _key, _posture_worker in _posture_workers.items():
        if _posture_qs.value(f"posture/{_key}_enabled", False, type=bool):
            _posture_worker.start()

    # S2-5: ambient health worker → verdict refresh (header, Home, tray) + Home's 7-day line
    health_worker.result_ready.connect(window._on_health_snapshot)

    # S4-5: all-quiet opt-in notification — show once per day when no alerts fired
    try:
        from PyQt6.QtCore import QSettings as _QSettings
        from modules.quiet_notifier import check_and_maybe_notify as _check_quiet
        _qs4 = _QSettings("NetSentinel", "NetSentinel")
        _quiet = _check_quiet(store, _qs4.value, _qs4.setValue)
        if _quiet and window._tray_manager.is_available():
            window._tray_manager.show_notification(
                _quiet.headline, _quiet.sub_text, severity="INFO"
            )
    except Exception:
        pass  # non-fatal — quiet notifier is cosmetic

    # S8-1: morning briefing — opt-in daily 3-bullet summary, default off
    try:
        from PyQt6.QtCore import QSettings as _QSettings5, QTimer as _BriefingTimer
        from modules.morning_briefing import check_and_build_briefing as _check_briefing

        def _do_morning_briefing_check() -> None:
            try:
                _qs5 = _QSettings5("NetSentinel", "NetSentinel")
                _briefing = _check_briefing(store, _qs5.value, _qs5.setValue)
                if _briefing and window._tray_manager.is_available():
                    window._tray_manager.show_notification(
                        _briefing.headline, "\n".join(_briefing.bullets),
                        severity="INFO",
                        on_click=lambda: window._nav_rail_go_to("Home"),
                    )
            except Exception:
                pass  # non-fatal — morning briefing is cosmetic

        _do_morning_briefing_check()
        # Recurring check — the gating hour may not have arrived yet at startup.
        _briefing_timer = _BriefingTimer(window)
        _briefing_timer.timeout.connect(_do_morning_briefing_check)
        _briefing_timer.start(15 * 60 * 1000)  # check every 15 minutes
    except Exception:
        pass  # non-fatal — morning briefing is cosmetic

    # S8-3: "Email me this report →" on the weekly report card
    from ui.widgets.weekly_report_card import email_weekly_report
    window._home_page.email_weekly_report_requested.connect(
        lambda: email_weekly_report(store, notif_router))

    # Pre-populate Devices table and Network Map from the last MetricStore scan so
    # the app is never blank on startup — a live scan replaces this data normally.
    _splash_msg("Restoring last scan…")
    try:
        window._restore_cached_scan()
    except Exception:
        pass  # non-fatal — startup cache restore is best-effort

    # From now on, and not only after a scan: the router and the devices the user watches.
    window._m1_restart_availability_worker({})

    # ── Show window / close splash ────────────────────────────────────────────
    if not _start_minimised:
        _splash_msg("Ready.", process_events=False)
        if not window.isVisible():
            # Non-maximized path: window was not shown during _restore_settings().
            window.show()
        # _splash.close() fires the Qt event loop which delivers the first WM_PAINT
        # to the main window and hides the splash in the same DWM compositing frame.
        # (The maximized-restore-rect fix used to run here, one tick later via a
        # QTimer.singleShot(0, ...) — that native SetWindowPlacement call could
        # race Qt's first paint under chaos/monkey-test CPU load and expose the
        # deliberately-unpainted backbuffer as a solid white/black flash. It now
        # runs on the hidden window before showMaximized(), inside
        # app_settings.restore_settings() — see fix_maximized_restore_rect().)
        _splash.close()
    else:
        _splash.close()
        if _without_tray:
            window.showMinimized()      # in the taskbar, or nobody could see or end it

    # RULE-WIN10 fallback. Idempotent — a no-op once the splash warmup succeeded.
    # Covers the two cases where it did not: --minimised (no splash was ever shown)
    # and a splash that could not serve an accessibility provider. Leaving the
    # process cold here means the first UIA client to connect logs 0x8001010d.
    warm_up_uia_provider(int(window.winId()))

    # Tray icon — guaranteed show, independent of window.show() ever running.
    # showEvent() (ui/header.py) already shows it for a normal launch, but a
    # tray-only (_start_minimised) launch never calls window.show() at all, so
    # showEvent() never fires — without this, that launch is a running process
    # with zero UI affordance (no window, no tray icon, unkillable except via
    # Task Manager). This site is past every _splash_msg() pump in main(), so
    # the earliest turn that can run the QTimer callback is inside the real
    # app.exec() — the same COM-reentrancy safety showEvent() gets, expressed
    # as the actual invariant (RULE-WIN10) rather than a proxy for it. Guarded
    # by the same _tray_icon_shown flag showEvent() uses, so whichever of the
    # two fires first wins and the other call site is a no-op.
    def _ensure_tray_icon_shown() -> None:
        if not getattr(window, "_tray_icon_shown", False):
            window._tray_icon_shown = True
            if getattr(window, "_tray_manager", None) is not None:
                window._tray_manager.show_tray_icon()
    from PyQt6.QtCore import QTimer as _TrayIconTimer
    _tray_icon_timer = _TrayIconTimer(window)
    _tray_icon_timer.setSingleShot(True)
    _tray_icon_timer.timeout.connect(_ensure_tray_icon_shown)
    _tray_icon_timer.start(0)

    _end_with_the_session(app, window)

    # Second-instance → raise this window to the front
    def _on_second_instance() -> None:
        conn = _instance_server.nextPendingConnection()
        if conn:
            conn.waitForReadyRead(200)
        window.show_main_window()
        window.setWindowState(
            (window.windowState() & ~Qt.WindowState.WindowMinimized)
            | Qt.WindowState.WindowActive
        )
        window.raise_()
        window.activateWindow()

    if _instance_server is not None:
        _instance_server.newConnection.connect(_on_second_instance)
        if _start_minimised and _somebody_knocked():
            _on_second_instance()       # while this one was still starting, out of sight

    # H10: check logging milestones at startup (deferred so DB is warmed up)
    from PyQt6.QtCore import QTimer as _MilestoneTimer
    _MilestoneTimer.singleShot(
        2000, lambda: window._home_page._check_logger_milestones()
    )

    # Startup task: auto-start Network Logger when launched by Windows startup task
    if _startup_logger:
        window._start_logger_if_needed()
    if sys.platform.startswith("linux"):
        from modules.autostart_linux import follow_the_program
        try:
            follow_the_program()
        except OSError as exc:
            logging.getLogger(__name__).info("the autostart entry could not be renewed: %s", exc)
        from modules.utils import install_channel, is_admin
        from ui.linux_notices import no_need_for_root, one_command_for_the_snap, watch_for_an_update
        watch_for_an_update(window)
        if is_admin() and install_channel() != "source":
            no_need_for_root(window)
        elif install_channel() == "snap":
            one_command_for_the_snap(window)

    # ── Tracemalloc profiling (activated by NETSENTINEL_TRACEMALLOC=1 env var) ──
    # Set by tools/monkey_test.py --tracemalloc to identify retained object types
    # during long chaos runs. Logs the top-20 allocation sites every 60 s to
    # get_app_data_dir()/tracemalloc_snapshots.log via a dedicated FileHandler —
    # "netsentinel.tracemalloc" has no other handler attached anywhere, so
    # without this the snapshots were previously logged into the void.
    #
    # CRITICAL — tracemalloc must (a) trace only 1 frame per allocation, and (b) be
    # activated a few seconds INTO the event loop, never inline here (RULE-TM1).
    # tracemalloc.start(N) captures an N-frame Python traceback on EVERY allocation;
    # cost scales with N. The old start(25) slowed the process ~7x, and running it
    # before app.exec() dragged the first paint/layout storm (which happens once the
    # loop starts) from ~11 s to ~78 s of window-appear time — past
    # tools/monkey_test.py's 60 s connect timeout, so every --tracemalloc soak phase
    # died at launch with exit 2 ("Timed out waiting for window") and the hours-long
    # memory soak never ran. The 24 extra frames were pure overhead: the snapshot
    # loop below only ever groups by "lineno" (statistics/compare_to), which uses the
    # TOP frame alone — so start(1) gives an identical leak report for ~1/25th the
    # cost. Deferring the start ~3 s in additionally lets the window paint at full
    # speed; the snapshot loop's own 60 s warmup means no leak data is lost.
    if os.environ.get("NETSENTINEL_TRACEMALLOC") == "1":
        from PyQt6.QtCore import QTimer as _TmActivateTimer

        def _activate_tracemalloc() -> None:
            import tracemalloc as _tm
            import logging as _logging
            import threading as _threading
            from modules.utils import get_app_data_dir as _gad_tracemalloc
            # 1 frame only — the snapshot loop groups by "lineno" (top frame), so
            # deeper tracebacks add cost without changing the report. Bump this only
            # if you switch the snapshot analysis to statistics("traceback").
            _tm.start(1)
            _tm_log = _logging.getLogger("netsentinel.tracemalloc")
            _tm_log.setLevel(_logging.DEBUG)
            _tm_log.propagate = False
            if not _tm_log.handlers:
                try:
                    _tm_path = os.path.join(str(_gad_tracemalloc()), "tracemalloc_snapshots.log")
                    _tm_handler = _logging.FileHandler(_tm_path, mode="w", encoding="utf-8")
                    _tm_handler.setFormatter(_logging.Formatter("%(asctime)s %(message)s"))
                    _tm_log.addHandler(_tm_handler)
                except Exception:
                    pass  # file handler is optional — snapshot loop still runs, just logs nowhere
            _tm_baseline: list = []

            def _tm_snapshot_loop() -> None:
                import time as _time
                _time.sleep(60)   # let the app warm up before first snapshot
                while True:
                    _time.sleep(60)
                    try:
                        snap = _tm.take_snapshot()
                        stats = snap.statistics("lineno")
                        _tm_log.info("=== tracemalloc top-20 (by current size) ===")
                        for s in stats[:20]:
                            _tm_log.info("  %s", s)
                        if _tm_baseline:
                            diff = snap.compare_to(_tm_baseline[-1], "lineno")
                            _tm_log.info("=== tracemalloc diff vs previous snapshot ===")
                            for d in diff[:20]:
                                _tm_log.info("  %s", d)
                        _tm_baseline[:] = [snap]  # keep only the last snapshot for diff
                    except Exception as _e:
                        _tm_log.warning("tracemalloc snapshot failed: %s", _e)

            _tm_thread = _threading.Thread(target=_tm_snapshot_loop, daemon=True,
                                           name="tracemalloc-sampler")
            _tm_thread.start()

        # Fire once, ~3 s after app.exec() begins — the window has already painted by
        # then, so the expensive first paint is not slowed by tracemalloc bookkeeping.
        _TmActivateTimer.singleShot(3000, _activate_tracemalloc)
    # ─────────────────────────────────────────────────────────────────────────

    # ── gc object census (activated by NETSENTINEL_GC_CENSUS=1 env var) ──────
    # Set by tools/monkey_test.py --gc-census. tracemalloc (above) only sees
    # Python-heap allocations, not the C++ objects a QWidget/QObject Python
    # wrapper references (RULE-WIN8) — a 2026-07-24 wild-soak diagnostic found
    # tracemalloc's Python-heap view topping out ~23MB across a full hour while
    # RSS climbed to a 1780.7MB peak, ruling out pure-Python growth as the
    # driver. This is the proposed follow-up: gc.get_objects() DOES see every
    # live Python-side wrapper object, so a class whose *count* keeps climbing
    # (independent of tracemalloc's per-allocation *byte* view) points at a
    # widget/figure retention leak instead of a raw-bytes leak.
    # Same deferred-activation shape as the tracemalloc block for consistency,
    # though a point-in-time gc.get_objects() census has no per-allocation
    # tracing cost, so it should not carry RULE-TM1's startup-slowdown risk.
    if os.environ.get("NETSENTINEL_GC_CENSUS") == "1":
        from PyQt6.QtCore import QTimer as _GcActivateTimer

        def _activate_gc_census() -> None:
            import gc as _gc
            import logging as _logging
            import threading as _threading
            from collections import Counter as _Counter
            from modules.utils import get_app_data_dir as _gad_gc

            _gc_log = _logging.getLogger("netsentinel.gc_census")
            _gc_log.setLevel(_logging.DEBUG)
            _gc_log.propagate = False
            if not _gc_log.handlers:
                try:
                    _gc_path = os.path.join(str(_gad_gc()), "gc_census.log")
                    _gc_handler = _logging.FileHandler(_gc_path, mode="w", encoding="utf-8")
                    _gc_handler.setFormatter(_logging.Formatter("%(asctime)s %(message)s"))
                    _gc_log.addHandler(_gc_handler)
                except Exception:
                    pass  # file handler is optional — census loop still runs, just logs nowhere

            def _gc_census_loop() -> None:
                import time as _time
                _time.sleep(60)   # let the app warm up before first census
                while True:
                    _time.sleep(60)
                    try:
                        # No explicit gc.collect() here (RULE-WIN4): forcing a full collection
                        # cycle can run arbitrary __del__/weakref finalizers for Qt-wrapped
                        # objects on THIS background thread rather than the GUI thread, which
                        # can corrupt Qt's event-loop state on Windows. get_objects() alone is a
                        # pure read with no finalization side effects; a roughly-constant amount
                        # of not-yet-swept cyclic garbage doesn't bias the growth TREND we care
                        # about across snapshots.
                        counts = _Counter(type(o).__name__ for o in _gc.get_objects())
                        _gc_log.info("=== gc census top-30 (by live count), total=%d ===",
                                     sum(counts.values()))
                        for name, n in counts.most_common(30):
                            _gc_log.info("  %s: %d", name, n)
                    except Exception as _e:
                        _gc_log.warning("gc census failed: %s", _e)

            _gc_thread = _threading.Thread(target=_gc_census_loop, daemon=True,
                                           name="gc-census-sampler")
            _gc_thread.start()

        # Fire once, ~3 s after app.exec() begins, mirroring the tracemalloc timer.
        _GcActivateTimer.singleShot(3000, _activate_gc_census)
    # ─────────────────────────────────────────────────────────────────────────

    # ── Virtual-memory region census (activated by NETSENTINEL_VMEM_CENSUS=1) ──
    # Set by tools/monkey_test.py --vmem-census. Both CPython-visible angles are
    # exhausted (2026-07-24 diagnostic): --tracemalloc showed Python-heap BYTES flat
    # ~23MB and --gc-census showed live-object COUNT flat (+8%), while RSS climbed
    # +200% across a full wild-chaos hour — so the driver is native memory with NO
    # Python-side object at all. This census walks the process's OWN address space via
    # VirtualQuery (a pure metadata read — no per-allocation tracing, so no RULE-TM1
    # startup-slowdown risk) and buckets committed bytes by region Type
    # (Private / Mapped / Image) × Protect, plus a committed-region COUNT per bucket
    # (a rising count against rising bytes is a native-heap-fragmentation signal). It
    # answers WHICH native region holds the growth — Private/committed
    # (CRT-heap-traceable, so UMDH can then name the allocation site) vs Mapped
    # (GDI/section/GPU surfaces, UMDH-blind) vs Image (unexpected). Windows-only:
    # VirtualQuery is a kernel32 call, and the env var is only ever set by the
    # Windows-only monkey harness.
    if os.environ.get("NETSENTINEL_VMEM_CENSUS") == "1" and sys.platform == "win32":
        from PyQt6.QtCore import QTimer as _VmActivateTimer

        def _activate_vmem_census() -> None:
            import ctypes as _ctypes
            import logging as _logging
            import threading as _threading
            from modules.utils import get_app_data_dir as _gad_vm

            _vm_log = _logging.getLogger("netsentinel.vmem_census")
            _vm_log.setLevel(_logging.DEBUG)
            _vm_log.propagate = False
            if not _vm_log.handlers:
                try:
                    _vm_path = os.path.join(str(_gad_vm()), "vmem_census.log")
                    _vm_handler = _logging.FileHandler(_vm_path, mode="w", encoding="utf-8")
                    _vm_handler.setFormatter(_logging.Formatter("%(asctime)s %(message)s"))
                    _vm_log.addHandler(_vm_handler)
                except Exception:
                    pass  # file handler is optional — census loop still runs, just logs nowhere

            class _MBI(_ctypes.Structure):
                # 64-bit MEMORY_BASIC_INFORMATION. ctypes' natural alignment inserts the
                # 4-byte pad before RegionSize (SIZE_T, 8-aligned) and the trailing pad,
                # giving the documented sizeof == 48. Do NOT add explicit padding fields
                # — that would double the padding and corrupt every field read.
                _fields_ = [
                    ("BaseAddress",       _ctypes.c_void_p),
                    ("AllocationBase",    _ctypes.c_void_p),
                    ("AllocationProtect", _ctypes.c_ulong),
                    ("RegionSize",        _ctypes.c_size_t),
                    ("State",             _ctypes.c_ulong),
                    ("Protect",           _ctypes.c_ulong),
                    ("Type",              _ctypes.c_ulong),
                ]

            # Local WinDLL handle with declared types (RULE-WIN11) — never mutate the
            # cached ctypes.windll.kernel32 function objects (process-global).
            _k32 = _ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
            _k32.VirtualQuery.restype  = _ctypes.c_size_t
            _k32.VirtualQuery.argtypes = [_ctypes.c_void_p, _ctypes.c_void_p, _ctypes.c_size_t]

            _MEM_COMMIT    = 0x1000
            _MEM_PRIVATE   = 0x20000
            _MEM_MAPPED    = 0x40000
            _MEM_IMAGE     = 0x1000000
            _PAGE_GUARD    = 0x100
            _PAGE_NOACCESS = 0x01
            _EXEC_MASK     = 0xF0            # PAGE_EXECUTE* protections occupy the 0xF0 nibble
            _MAX_ADDR      = 0x7FFFFFFFFFFF  # user-mode address ceiling on x64
            _MBI_SIZE      = _ctypes.sizeof(_MBI)

            def _walk() -> dict:
                mbi = _MBI()
                addr = 0
                buckets: dict = {
                    "private_rw":    [0, 0],
                    "private_exec":  [0, 0],
                    "private_other": [0, 0],
                    "mapped":        [0, 0],
                    "image":         [0, 0],
                }
                while addr < _MAX_ADDR:
                    if not _k32.VirtualQuery(_ctypes.c_void_p(addr), _ctypes.byref(mbi), _MBI_SIZE):
                        break  # past the top of the address space
                    size = int(mbi.RegionSize)
                    if size <= 0:
                        break
                    if mbi.State == _MEM_COMMIT:
                        t, p = mbi.Type, mbi.Protect
                        if t == _MEM_IMAGE:
                            key = "image"
                        elif t == _MEM_MAPPED:
                            key = "mapped"
                        elif t == _MEM_PRIVATE:
                            if p & (_PAGE_GUARD | _PAGE_NOACCESS):
                                key = "private_other"
                            elif p & _EXEC_MASK:
                                key = "private_exec"
                            else:
                                key = "private_rw"
                        else:
                            key = "private_other"
                        buckets[key][0] += size
                        buckets[key][1] += 1
                    next_addr = int(mbi.BaseAddress or 0) + size
                    if next_addr <= addr:
                        break  # no forward progress — stop rather than spin
                    addr = next_addr
                return buckets

            def _vm_census_loop() -> None:
                import time as _time
                try:
                    import psutil as _psutil
                    _self = _psutil.Process()
                except Exception:
                    _self = None  # rss column just shows 0 if psutil is unavailable
                _mb = 1024 * 1024
                _vm_log.info("vmem census started (MEMORY_BASIC_INFORMATION sizeof=%d, expect 48)",
                             _MBI_SIZE)
                _time.sleep(60)   # let the app warm up before first census
                while True:
                    _time.sleep(60)
                    try:
                        b = _walk()
                        total = sum(v[0] for v in b.values())
                        rss = _self.memory_info().rss if _self is not None else 0
                        _vm_log.info(
                            "=== vmem census: rss=%.1f MB committed_total=%.1f MB regions=%d ===",
                            rss / _mb, total / _mb, sum(v[1] for v in b.values()),
                        )
                        for name in ("private_rw", "private_exec", "private_other", "mapped", "image"):
                            byts, cnt = b[name]
                            _vm_log.info("  %-14s %9.1f MB  (%d regions)", name, byts / _mb, cnt)
                    except Exception as _e:
                        _vm_log.warning("vmem census failed: %s", _e)

            _vm_thread = _threading.Thread(target=_vm_census_loop, daemon=True,
                                           name="vmem-census-sampler")
            _vm_thread.start()

        # Fire once, ~3 s after app.exec() begins, mirroring the tracemalloc/gc timers.
        _VmActivateTimer.singleShot(3000, _activate_vmem_census)
    # ─────────────────────────────────────────────────────────────────────────

    ret = app.exec()
    # On every real quit, Dashboard.closeEvent() drains all background workers
    # (register_external_worker) and hard-exits via os._exit(0) BEFORE app.exec()
    # can return — so worker/hardware/store cleanup lives there, not here. This
    # line is reached only if the Qt event loop ever exits without going through
    # that path; keep a clean process exit for that case.
    sys.exit(ret)


if __name__ == "__main__":
    # MUST be first: lets PyInstaller-frozen subprocesses started by
    # multiprocessing.Process re-enter the correct target function instead
    # of re-launching the GUI.
    import multiprocessing
    multiprocessing.freeze_support()

    if "--smoke" in sys.argv:
        _smoke_test()
    if "--smoke-maps" in sys.argv:
        _smoke_maps()
    if "--smoke-listen" in sys.argv:
        _smoke_listen()
    if "--audit-alerts" in sys.argv:
        _audit_alerts()
    if "--audit" in sys.argv:
        _audit()
    if "--headless" in sys.argv:
        _headless()
    try:
        main()
    except Exception:  # noqa: BLE001
        import traceback
        _fatal("Unexpected error", _CRASH_BODY, details=traceback.format_exc())


