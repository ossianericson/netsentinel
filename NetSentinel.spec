# -*- mode: python ; coding: utf-8 -*-
"""
NetSentinel — PyInstaller build specification.

This is the SINGLE SOURCE OF TRUTH for the packaged executable.
Edit this file when adding new modules or dependencies.
build.bat and .github/workflows/release.yml both reference it so
changes propagate to all platforms automatically.

What it makes (why: docs/spikes/one-folder-build.md):
    Windows   dist/NetSentinel/       NetSentinel.exe and its libraries in app-<version>/
    macOS     dist/NetSentinel.app
    Linux     dist/NetSentinel/       NetSentinel, the helper netsentinel-net and their libraries in _internal/;
                                      packaging/linux/build_packages.py makes the .deb and the AppImage from it

Build (production, windowed):
    pyinstaller NetSentinel.spec

Debug build (keeps a console window so print/traceback output is visible):
    set NETSENTINEL_DEBUG=1 && pyinstaller NetSentinel.spec   (Windows)
    NETSENTINEL_DEBUG=1 pyinstaller NetSentinel.spec           (macOS/Linux)
"""

import os
import sys

# Windows VERSIONINFO resource. An unsigned PE with no version metadata is a
# reputation penalty (see packaging/version_info.py); the version is read from
# app.py, the canonical source, so there is no extra bump target to keep in sync.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(SPEC)), "packaging"))
from version_info import build_version_info, read_version  # noqa: E402

from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

# ── Build mode ────────────────────────────────────────────────────────────────
# Set NETSENTINEL_DEBUG=1 to get a console window for troubleshooting.
_debug_build = os.environ.get("NETSENTINEL_DEBUG", "0") == "1"

# ── Data files ────────────────────────────────────────────────────────────────
datas = [
    ("offenders.json", "."),
    ("assets/icons", "assets/icons"),
    ("assets/js",    "assets/js"),
    ("ui/assets", "ui/assets"),
    ("data/catalogue.json",      "data"),
    ("data/ieee_oui.tsv.gz",     "data"),
    ("data/glossary.json",       "data"),
    ("data/service_map.json",    "data"),
    ("data/curriculum_map.json", "data"),
    ("data/plugin_hashes_superseded.json", "data"),
    ("plugins/zte_plugin.py", "plugins"),
    ("plugins/deco_plugin.py", "plugins"),
    ("plugins/fritzbox_plugin.py", "plugins"),
    ("plugins/unifi_plugin.py", "plugins"),
    ("plugins/asus_plugin.py", "plugins"),
    ("plugins/netgear_plugin.py", "plugins"),
    ("plugins/mikrotik_plugin.py", "plugins"),
    ("plugins/openwrt_plugin.py", "plugins"),
    ("plugins/synology_plugin.py", "plugins"),
    ("plugins/ha_plugin.py", "plugins"),
]
if sys.platform.startswith("linux"):
    datas.append(("assets/fonts", "assets/fonts"))      # ui/linux_fonts.py

# ── Collect whole packages (data + binaries + submodule tree) ─────────────────
# PyInstaller cannot auto-discover dynamically-loaded backends and lazy-loaded
# protocol layers, so we collect every file for these packages.
binaries: list = []
hiddenimports: list = [
    # PyQt6 Qt modules that are loaded at runtime via dynamic dispatch
    "PyQt6.sip",
    "PyQt6.QtCore",
    "PyQt6.QtWidgets",
    "PyQt6.QtGui",
    "PyQt6.QtNetwork",
    "PyQt6.QtPrintSupport",
    "PyQt6.QtSvg",
    "PyQt6.QtOpenGL",
    "PyQt6.QtOpenGLWidgets",
    # PyQt6-WebEngine — lazy-imported in network_map_page; must be explicit so
    # PyInstaller's hook-PyQt6.QtWebEngineWidgets.py fires and bundles
    # QtWebEngineProcess.exe, .pak resources, ICU data and locale files.
    "PyQt6.QtWebEngineWidgets",
    "PyQt6.QtWebEngineCore",
    "PyQt6.QtWebChannel",
    # Matplotlib backend used by ui/live_graph.py
    "matplotlib.backends.backend_qtagg",
    # speedtest-cli
    "speedtest",
    # psutil (process/network stats)
    "psutil",
    "psutil._pswindows",
    # keyring platform backends
    "keyring",
    "keyring.backends.Windows",
    "keyring.backends.fail",
    # Flask and dependencies (REST API)
    "flask",
    "flask.json",
    "werkzeug",
    "werkzeug.serving",
    "werkzeug.routing",
    "jinja2",
    "click",
    "itsdangerous",
    # ── nethelper/ — listens to the network and sends the questions ───────────
    "nethelper.adapter",
    "nethelper.frames",
    "nethelper.link_linux",
    "nethelper.link_pcap",
    "nethelper.listeners",
    "nethelper.netlink",
    "nethelper.ops",
    "nethelper.probes",
    "nethelper.radio",
    "nethelper.rights",
    "nethelper.service",
    "nethelper.session",
    # ── modules/ — every backend module listed explicitly ─────────────────────
    "modules.adaptive_timing",
    "modules.alert_baseline",
    "modules.alert_engine",
    "modules.alert_engine_checks",
    "modules.alert_engine_checks2",
    "modules.alert_engine_checks3",
    "modules.alert_engine_checks4",
    "modules.alert_engine_checks5",
    "modules.alert_engine_internet",
    "modules.alert_engine_cycle",
    "modules.alert_engine_routing",
    "modules.alert_sensitivity",
    "modules.root_cause_correlator_alerts",
    "modules.alert_pattern_detector",
    "modules.alert_suppressor",
    "modules.alert_types",
    "modules.quiet_notifier",
    "modules.morning_briefing",
    "modules.weekly_report",
    "modules.app_traffic_classifier",
    "modules.cdn_ranges",
    "modules.traffic_insights",
    "modules.service_bandwidth_overlay",
    "modules.health_score",
    "modules.isp_vs_router_test",
    "modules.arp_monitor",
    "modules.arp_identity_triage",
    "modules.arp_watch",
    "modules.live_protocol_feed",
    "modules.availability_monitor",
    "modules.bandwidth_monitor",
    "modules.capture",
    "modules.cert_auto_enroll",
    "modules.cert_monitor",
    "modules.cloud_metadata",
    "modules.chart_fonts",
    "modules.colours",
    "modules.console_codec",
    "modules.crash_net",
    "modules.log_rotation",
    "modules.app_logging",
    "modules.version",
    "modules.app_health",
    "modules.app_health_catalogue",
    "modules.error_text",
    "modules.environment_fingerprint",
    "modules.session_record",
    "modules.diagnostic_report",
    "modules.combined_discovery",
    "modules.config_baseline",
    "modules.credentialed_scan",
    "modules.credentialed_scan_helpers",
    "modules.cve_admin",
    "modules.cve_cpe",
    "modules.cve_lookup",
    "modules.cve_recheck",
    "modules.deco_client",
    "modules.device_admin",
    "modules.device_baseline",
    "modules.device_classification",
    "modules.device_classifier",
    "modules.device_classifier_rules",
    "modules.device_reenrichment",
    "modules.vendor_hints",
    "modules.device_identity",
    "modules.device_importance",
    "modules.device_types",
    "modules.device_health_summary",
    "modules.device_naming",
    "modules.device_stability",
    "modules.device_tracker",
    "modules.dhcp_detector",
    "modules.dhcp_fingerprint",
    "modules.dhcp_lease_scanner",
    "modules.dhcp_watch",
    "modules.dns_correlator",
    "modules.dns_zone_scanner",
    "modules.evidence",
    "modules.firewall_control",
    "modules.ha_detector",
    "modules.exposure_watch",
    "modules.internet_exposure",
    "modules.https_trust",
    "modules.internet_state",
    "modules.uptime_summary",
    "modules.iot_baseline",
    "modules.log_chart",
    "modules.mac_lookup",
    "modules.mac_registry",
    "modules.maintenance_window",
    "modules.metric_store",
    "modules.metric_store_schema",
    "modules.metric_store_queries",
    "modules.metric_store_queries_uptime",
    "modules.metric_store_queries_metrics",
    "modules.metric_store_writes_device",
    "modules.metric_store_writes_batch",
    "modules.metric_store_lifecycle",
    "modules.metric_store_rollup",
    "modules.name_resolver",
    "modules.net_helper",
    "modules.network_benchmark",
    "modules.network_diagnostics",
    "modules.network_log_writer",
    "modules.network_logger",
    "modules.probe_settings",
    "modules.probe_check",
    "modules.probe_reachability",
    "modules.network_map_cache",
    "modules.network_segments",
    "modules.topology_cytoscape",
    "modules.topology_cytoscape_html",
    "modules.topology_cytoscape_style",
    "modules.topology_layout",
    "modules.topology_layouts",
    "modules.topology_snapshot",
    "modules.nl_query",
    "modules.notification_channels",
    "modules.notification_router",
    "modules.alert_audit",
    "modules.scan_guidance_audit",
    "modules.alert_remediation",
    "modules.nspkg",
    "modules.os_fingerprint",
    "modules.oui_table",
    "modules.packed_linux",
    "modules.ping",
    "modules.plain_probes",
    "modules.plugin_system",
    "modules.plugin_tools",
    "modules.snap_passwords",
    "modules.port_scanner",
    "modules.port_sweep",
    "modules.private_endpoint_checker",
    "modules.process_monitor",
    "modules.relevance",
    "modules.report_exporter",
    "modules.report_isp",
    "modules.report_html",
    "modules.report_pdf",
    "modules.report_scheduler",
    "modules.rest_api",
    "modules.risk_scorer",
    "modules.rogue_device",
    "modules.diagnostic_card",
    "modules.forum_export",
    "modules.report_sanitizer",
    "modules.lab_scenarios",
    "modules.lab_progress",
    "modules.lab_achievements",
    "modules.curriculum_map",
    "modules.root_cause_correlator",
    "modules.root_cause_types",
    "modules.layer_watch",
    "modules.layer_watch_findings",
    "modules.layer_watch_probes",
    "modules.connection_timing",
    "modules.ipv6_health",
    "modules.path_mtu",
    "modules.modem_context",
    "modules.load_burst",
    "modules.settle_window",
    "modules.topology_share",
    "modules.scheduler",
    "modules.service_monitor",
    "modules.service_diagnostics",
    "modules.service_diagnostics_probes",
    "modules.traceroute_parse",
    "modules.service_escalation",
    "modules.proactive_digest",
    "modules.digest_bullets",
    "modules.scheduled_speed_test",
    "modules.single_instance",
    "modules.smb_enumerator",
    "modules.snmp_poller",
    "modules.snmp_trap_receiver",
    "modules.firewall_rules",
    "modules.service_mapper",
    "modules.scan_persistence",
    "modules.scan_status_md",
    "modules.speed_drop_detector",
    "modules.speed_tester",
    "modules.speed_tester_backends",
    "modules.speed_tester_servers",
    "modules.storm_analyser",
    "modules.stp_detector",
    "modules.suggestion_engine",
    "modules.review_prompt",
    "modules.syn_scanner",
    "modules.syslog_receiver",
    "modules.threat_intel",
    "modules.tls_checker",
    "modules.trend_analyser",
    "modules.hw_detect",
    "modules.network_infrastructure",
    "modules.autostart",
    "modules.autostart_linux",
    "modules.startup_task",
    "modules.app_paths",
    "modules.utils",
    "modules.utils_net",
    "modules.utils_platform",
    "modules.wifi_heatmap",
    "modules.wifi_scanner",
    # ── ui/ — shell and all page modules ──────────────────────────────────────
    "ui.dashboard",
    "ui.scan_wiring",
    "ui.scan_enrichment",
    "ui.header",
    "ui.native_chrome",
    "ui.uia_warmup",
    "ui.linux_notices",
    "ui.linux_fonts",
    "ui.tabs",
    "ui.tabs_helpers",
    "ui.tabs_scan",
    "ui.tabs_network",
    "ui.tabs_diag",
    "ui.tabs_logger",
    "ui.tabs_analysis",
    "ui.tabs_analysis_isp",
    "ui.tabs_recon",
    "ui.tabs_diag_extra",
    "ui.nav",
    "ui.nav.rail",
    "ui.nav.builder",
    "ui.nav.lazy_page",
    "ui.monitor_state",
    "ui.internet_notice",
    "ui.theme_change",
    "ui.shutdown",
    "ui.plugin_page_mixin",
    "ui.command_palette",
    "ui.help",
    "ui.help_tab",
    "ui.app_settings",
    "ui.empty_state",
    "ui.expanding_table",
    "ui.guided_tour",
    "ui.live_graph",
    "ui.npcap_banner",
    "ui.scan_settings",
    "ui.app_health_bridge",
    "ui.error_display",
    "ui.worker_error_catalogue",
    "ui.skeleton",
    "ui.device_labels",
    "ui.styles",
    "ui.system_tray",
    "ui.topology_widget",
    "ui.pages.network_map_page",
    "ui.pages.automation_page",
    "ui.pages.baseline_page",
    "ui.pages.cert_page",
    "ui.pages.connections_page",
    "ui.pages.cve_page",
    "ui.pages.dhcp_lease_page",
    "ui.pages.discover_page",
    "ui.pages.discover_data",
    "ui.pages.home_suggestions",
    "ui.pages.home_data_mixin",
    "ui.pages.notif_extra_channels",
    "ui.pages.notif_alert_history",
    "ui.pages.notif_dep_card",
    "ui.pages.notif_routing_matrix",
    "ui.pages.dns_zone_page",
    "ui.pages.geo_map_page",
    "ui.pages.history_page",
    "ui.pages.home_automation_page",
    "ui.pages.home_page",
    "ui.pages.inventory_page",
    "ui.pages.ip_calculator_page",
    "ui.pages.lab_mode_page",
    "ui.pages.app_traffic_page",
    "ui.pages.live_bandwidth_page",
    "ui.pages.log_hub_page",
    "ui.pages.log_source_panel",
    "ui.pages.maintenance_page",
    "ui.pages.mqtt_page",
    "ui.pages.network_doc_page",
    "ui.pages.notif_channel_panels",
    "ui.pages.notifications_page",
    "ui.pages.ookla_cli_banner",
    "ui.pages.overview_page",
    "ui.pages.protocol_viz_page",
    "ui.pages.reports_page",
    "ui.pages.service_diagnostics_page",
    "ui.pages.service_page",
    "ui.pages.settings_cards",
    "ui.pages.settings_page",
    "ui.pages.settings_probe_check",
    "ui.pages.snmp_trap_page",
    "ui.pages.speed_test_page",
    "ui.pages.syslog_page",
    "ui.pages.threat_intel_page",
    "ui.pages.trend_page",
    "ui.pages.troubleshoot_page",
    "ui.pages.trigger_builder_page",
    "ui.pages.uptime_page",
    "ui.pages.wifi_heatmap_page",
    "ui.widgets.environment_banner",
    "ui.widgets.unclean_exit_strip",
    "ui.widgets.review_card",
    "ui.widgets.app_health_strip",
    "ui.widgets.connection_ladder",
    "ui.widgets.explainer_panel",
    "ui.widgets.frame_anatomy_panel",
    "ui.widgets.badge_medallion",
    "ui.widgets.chrome_button",
    "ui.widgets.lab_canvas_card",
    "ui.widgets.lab_picker",
    "ui.widgets.lab_scoreboard",
    "ui.widgets.objective_badge",
    "ui.widgets.protocol_canvas",
    "ui.widgets.protocol_storyboard",
    "ui.widgets.signal_bar",
    "modules.protocol_animator",
    "modules.protocol_animator_extra",
    "modules.protocol_frames",
    "modules.settings_io",
    "modules.digest_builder",
    "modules.geo_locator",
    "modules.automation_hooks",
    "modules.trigger_expression",
    "modules.mqtt_publisher",
    "modules.plugin_registry",
    "modules.web_dashboard",
    "modules.zte_client",
    "modules.net_doc_generator",
    "modules.exporter",
    # ── ui/pages/ missing from original list ──────────────────────────────────
    "ui.pages.diagnosis_page",
    "ui.pages.monitor_overview_page",
    "ui.pages.security_overview_page",
    "ui.pages.rest_api_page",
    "ui.pages.timeline_page",
    "ui.pages.plugin_device_page",
    "ui.pages.wifi_monitor_page",
    # ── ui/widgets/ — all widget modules ──────────────────────────────────────
    "ui.widgets.diagnostic_card_widget",
    "ui.widgets.alert_drawer",
    "ui.widgets.animated_kpi",
    "ui.widgets.coach_mark",
    "ui.widgets.context_menu",
    "ui.widgets.density_toggle",
    "ui.widgets.device_popover",
    "ui.widgets.grade_coverage_box",
    "ui.widgets.device_detail_pane",
    "ui.widgets.device_detail_panels",
    "ui.widgets.inventory_dialogs",
    "ui.widgets.empty_state_card",
    "ui.widgets.home_widgets",
    "ui.widgets.home_session_widgets",
    "ui.widgets.jargon_tooltip",
    "ui.widgets.hub_card",
    "ui.widgets.hub_helpers",
    "ui.widgets.hub_plugin_template",
    "ui.widgets.kpi_bar",
    "ui.widgets.modem_signal_panel",
    "ui.widgets.overview_tile",
    "ui.widgets.page_header",
    "ui.widgets.pulsing_dot",
    "ui.widgets.skeleton",
    "ui.widgets.toast",
    "ui.widgets.bandwidth_hog_card",
    "ui.widgets.usage_insights_card",
    "ui.widgets.weekly_report_card",
    "ui.widgets.quick_check_window",
    "ui.widgets.scan_radar_widget",
    # ── MQTT / Home Assistant (imported in a try block, so named here) ────────
    "paho",
    "paho.mqtt",
    "paho.mqtt.client",
    # ── waitress WSGI server (REST API production backend) ────────────────────
    "waitress",
    "waitress.server",
    "waitress.task",
    # ── workers/ — all QThread workers ────────────────────────────────────────
    "workers.base_worker",
    "workers.availability_worker",
    "workers.cert_worker",
    "workers.dhcp_lease_worker",
    "workers.diagnosis_worker",
    "workers.dns_zone_worker",
    "workers.ha_worker",
    "workers.app_traffic_worker",
    "workers.iface_bw_worker",
    "workers.process_worker",
    "workers.proactive_probe_worker",
    "workers.probe_check_worker",
    "workers.reenrich_worker",
    "workers.report_email_worker",
    "workers.report_pdf_worker",
    "workers.report_scheduler_worker",
    "workers.rest_api_worker",
    "workers.scan_worker",
    "workers.service_diagnostics_worker",
    "workers.service_worker",
    "workers.snmp_trap_worker",
    "workers.speed_test_worker",
    "workers.syslog_worker",
    "workers.threat_intel_worker",
    "workers.hw_detect_worker",
    "workers.autostart_worker",
    "workers.firewall_worker",
    "workers.plugin_polling_worker",
    "workers.plugin_worker",
    "workers.wifi_monitor_worker",
    "workers.live_protocol_worker",
    "workers.net_helper_worker",
    "modules.passive_observer",
    "modules.linux_net",
    "modules.lldp_scanner",
    "modules.network_environment",
    "workers.passive_observer_worker",
    "workers.lldp_worker",
    "workers.health_worker",
    "workers.isp_vs_router_worker",
    "workers.bandwidth_worker",
    "ui.pages.hardware_integration_page",
    "ui.pages.plugin_guide",
    "ui.pages.plugin_wizard_mixin",
    "ui.pages.hardware_browse_mixin",
    "ui.widgets.credential_dialog",
]

for _pkg in ("matplotlib", "flask", "keyring"):
    _d, _b, _h = collect_all(_pkg)
    datas         += _d
    binaries      += _b
    hiddenimports += _h

# The libraries of the hardware integrations. A plugin is a plain file that is loaded at run time,
# so the build cannot see what it imports. The metadata holds each library's licence text.
for _pkg, _project in (
    ("asusrouter", "asusrouter"), ("fritzconnection", "fritzconnection"),
    ("openwrt_luci_rpc", "openwrt-luci-rpc"), ("pynetgear", "pynetgear"),
    ("pyunifi", "pyunifi"), ("routeros_api", "RouterOS-api"), ("tplinkrouterc6u", "tplinkrouterc6u"),
):
    hiddenimports += collect_submodules(_pkg)
    datas         += copy_metadata(_project)

# PyQt6 (GPL 3) and Qt (LGPL 3) ask for their licence text beside the program.
for _project in ("PyQt6", "PyQt6-Qt6", "PyQt6-WebEngine", "PyQt6-WebEngine-Qt6", "PyQt6-sip"):
    datas += copy_metadata(_project)

# PyQt6 is not collected whole. For the Qt modules named above, PyInstaller's own hooks add what
# they need to run: plug-ins, QtWebEngineProcess, its .pak files and the ICU data. The rest was
# 190 MB that the app never loads (Designer, video, 3D, type stubs).


def _never_used(name: str) -> bool:
    """Qt's own translations (the app loads none), WebEngine's languages except English, which it
    falls back to, and its developer tools. Not inside a macOS framework: its signature covers
    every file."""
    parts = name.replace("\\", "/").split("/")
    if parts[0] != "PyQt6" or any(part.endswith(".framework") for part in parts):
        return False
    return ("translations" in parts and parts[-1] != "en-US.pak"
            or parts[-1] == "qtwebengine_devtools_resources.pak")


# ── Analysis ──────────────────────────────────────────────────────────────────
a = Analysis(
    ["app.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # WebEngine's widgets need the Quick and Qml libraries, which come in as such. These three would
    # add every QML plug-in on top, with the 3D, video and control-style libraries behind them.
    # scapy is for the tests only: its licence (GPL 2 only) and PyQt6's do not fit into one program.
    # readline is for typing at a Python prompt, and brings a terminal library that the graphics drivers use too.
    excludes=["PyQt6.QtQml", "PyQt6.QtQuick", "PyQt6.QtQuickWidgets", "scapy", "readline"],
    noarchive=False,
)
a.datas = [entry for entry in a.datas if not _never_used(entry[0])]
if sys.platform.startswith("linux"):
    # Which of the build machine's libraries come along: packaging/linux/libraries.py says it and why.
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(SPEC)), "packaging", "linux"))
    from libraries import to_bring_along, with_a_starter_for_the_web  # noqa: E402
    a.binaries = with_a_starter_for_the_web(to_bring_along(a.binaries), os.path.join("packaging", "linux", "web-process"))

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,             # a folder: one packed file unpacks 763 MB into the temp folder at every start
    name="NetSentinel",
    # The version in the name lets an update put the new libraries next to the old ones and swap
    # the program file last, so an update that stops half-way leaves the old version working.
    # installer.iss removes the old folder at the end.
    contents_directory=f"app-{read_version()}" if sys.platform == "win32" else "_internal",
    debug=_debug_build,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=_debug_build,              # False in production, True for debug
    disable_windowed_traceback=True,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=build_version_info(
        internal_name="NetSentinel",
        description="NetSentinel - network security scanner and monitor",
    ) if sys.platform == "win32" else None,
    icon="assets/icons/NetSentinel.ico" if sys.platform == "win32" else None,
)

# Linux: what may listen to the network is a program of its own, so that neither systemd nor pkexec ever starts
# the window with a right of root (docs/spikes/linux-network-helper.md). It needs almost nothing of Python.
helper: list = []
if sys.platform.startswith("linux"):
    h = Analysis(["nethelper/__main__.py"], pathex=["."],
                 excludes=["PyQt6", "bz2", "email", "hashlib", "http", "lzma", "multiprocessing", "ssl", "unittest", "xml"])
    helper = [EXE(PYZ(h.pure), h.scripts, [], exclude_binaries=True, name="netsentinel-net", console=True, upx=False),
              to_bring_along(h.binaries), h.datas]

folder = COLLECT(  # noqa: F821 — PyInstaller injects this name at build time
    exe,
    a.binaries,
    a.datas,
    *helper,
    name="NetSentinel",
    strip=False,
    upx=False,
)

# macOS: wrap the folder in a .app bundle (only relevant on macOS)
if sys.platform == "darwin":
    app = BUNDLE(  # noqa: F821 — PyInstaller injects this name at build time
        folder,
        name="NetSentinel.app",
        icon="assets/icons/NetSentinel.ico",
        bundle_identifier="com.netsentinel.app",
        version=read_version(),     # without it the Mac app calls itself 0.0.0
        info_plist={
            "NSHighResolutionCapable": True,
            "NSRequiresAquaSystemAppearance": False,
        },
    )
