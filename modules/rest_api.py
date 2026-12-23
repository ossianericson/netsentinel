"""
REST API -- read-only local HTTP API for NetSentinel (Tier 2 item 5).

Exposes network scan data to external tools (Grafana, Home Assistant,
scripts) over a lightweight Flask server bound to 127.0.0.1 by default.

Security design (mandatory constraints from architecture.instructions.md):
  --¢ Binds 127.0.0.1:8765 by default -- never 0.0.0.0 without explicit opt-in
  --¢ Binding to 0.0.0.0 requires the user to toggle "Allow external access" in
    Settings AND acknowledge the warning label displayed there
  --¢ API key: secrets.token_hex(32), stored in OS keychain (RULE 22-A)
  --¢ Every request must present the key in the X-API-Key header (header-only)
  --¢ Disabled by default -- user must explicitly enable in Settings
  --¢ Read-only: no POST/PUT/DELETE endpoints are exposed

Endpoints:
  GET /health                    -- server heartbeat + uptime
  GET /dashboard                 -- self-contained browser dashboard (no auth; key embedded)
  GET /devices                   -- current known device inventory
  GET /alerts                    -- recent fired alerts (last 24h)
  GET /uptime/<ip>               -- uptime stats for a specific host
  GET /speed-history             -- speed test history (last 7 days)
  GET /grade                     -- last network grade result

Flask is an optional dependency. If not installed the module still imports
cleanly -- the worker will surface the missing dependency gracefully.
"""
from __future__ import annotations

import logging
import math
import secrets
import time
from urllib.parse import urlsplit

from modules.metric_store import MetricStore

log = logging.getLogger(__name__)

# â"€â"€ Keyring helper (RULE 22-A) â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€
_KR_SERVICE     = "NetSentinel"
_KR_API_KEY_KEY = "rest_api/api_key"

try:
    import keyring as _keyring
    _KEYRING_OK = True
except ImportError:
    _keyring = None  # type: ignore
    _KEYRING_OK = False


#: The key while the keychain does not keep one (none on this PC, or locked): gone when the app closes.
_session_key = ""


def _new_api_key() -> str:
    global _session_key
    key = secrets.token_hex(32)
    try:
        _keyring.set_password(_KR_SERVICE, _KR_API_KEY_KEY, key)
        _session_key = ""
    except Exception as exc:
        log.warning("The API key could not be saved to the OS keychain: %s", exc)
        _session_key = key
    return key


def get_or_create_api_key() -> str:
    """
    Return the stored API key, generating a new one if none exists.
    The key is stored in the OS keychain (RULE 22-A).
    """
    return get_stored_api_key() or _new_api_key()


def regenerate_api_key() -> str:
    """Generate and store a brand-new API key, invalidating the previous one."""
    return _new_api_key()


def api_key_is_kept() -> bool:
    """False while the key lives only until the app closes."""
    return not _session_key


def get_stored_api_key() -> str:
    """Return the API key in use, or empty string if none set."""
    if _session_key or not _KEYRING_OK:
        return _session_key
    try:
        return _keyring.get_password(_KR_SERVICE, _KR_API_KEY_KEY) or ""
    except Exception:
        return ""


# â"€â"€ Flask app factory â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€

FLASK_AVAILABLE = False
try:
    from flask import Flask, jsonify, request, abort  # type: ignore
    FLASK_AVAILABLE = True
except ImportError:
    pass  # non-fatal

_start_ts: float = time.time()


def create_app(store: MetricStore) -> "Flask":
    """
    Build the Flask application.  store is the MetricStore singleton injected
    from app.py -- all endpoints are read-only queries against this store.
    """
    if not FLASK_AVAILABLE:
        raise ImportError(
            "Flask is required for the REST API. Install it with:\n"
            "  pip install flask"
        )

    app = Flask("netsentinel_api")
    app.config["JSON_SORT_KEYS"] = False

    # â"€â"€ Auth middleware â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€

    @app.after_request
    def _cors(response):
        origin = request.headers.get("Origin", "")
        import re as _re
        if _re.match(r'^https?://(127\.0\.0\.1|localhost)(:\d+)?$', origin):
            response.headers["Access-Control-Allow-Origin"]  = origin
            response.headers["Access-Control-Allow-Headers"] = "X-API-Key, Content-Type"
            response.headers["Access-Control-Allow-Methods"] = "GET, OPTIONS"
        return response

    @app.before_request
    def _auth():
        # /health is public; /dashboard is restricted to localhost requests only
        if request.path == "/health":
            return None
        if request.path == "/dashboard":
            # The page holds the API key. A website can point its own name at 127.0.0.1 and
            # read it through the visitor's browser, so the name must be this PC's too.
            if (request.remote_addr not in ("127.0.0.1", "::1")
                    or urlsplit(f"//{request.host}").hostname not in ("127.0.0.1", "localhost", "::1")):
                abort(403, description="Dashboard is only accessible from localhost.")
            return None
        expected = get_stored_api_key()
        if not expected:
            abort(503, description="API key not configured -- enable the REST API in Settings first.")
        provided = request.headers.get("X-API-Key", "")
        if not secrets.compare_digest(provided.encode(), expected.encode()):
            abort(401, description="Invalid or missing API key.")
        return None

    # â"€â"€ Error handlers â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€

    @app.errorhandler(400)
    def _err400(e):
        return jsonify({"error": e.description}), 400

    @app.errorhandler(401)
    def _err401(e):
        return jsonify({"error": str(e)}), 401

    @app.errorhandler(404)
    def _err404(e):
        return jsonify({"error": "Not found"}), 404

    @app.errorhandler(503)
    def _err503(e):
        return jsonify({"error": str(e)}), 503

    # â"€â"€ Endpoints â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€

    def _hours(default: float) -> float:
        """The ``hours`` argument, capped at a year; 400 for anything but a positive number."""
        try:
            hours = float(request.args.get("hours", default))
        except ValueError:
            hours = 0.0
        if not 0 < hours:   # NaN fails this too
            abort(400, description="'hours' must be a positive number")
        return min(hours, 8760.0)

    @app.route("/health")
    def health():
        return jsonify({
            "status":     "ok",
            "uptime_s":   round(time.time() - _start_ts, 1),
            "version":    "2.8.0",
        })

    @app.route("/devices")
    def devices():
        return jsonify(store.query_known_devices_summary())

    @app.route("/alerts")
    def alerts():
        hours = _hours(24)
        rows = store.get_recent_alerts(hours=hours)
        return jsonify(rows)

    @app.route("/uptime/<ip>")
    def uptime(ip: str):
        hours = _hours(24)
        since = int(time.time()) - int(hours * 3600)
        rows = store.query_device_state_since(ip, since)
        if not rows:
            return jsonify({"ip": ip, "error": "No data found for this host."}), 404
        states = [dict(r) for r in rows]
        total  = len(states)
        from modules.metric_store_schema import REACHABLE_STATES
        up     = sum(1 for s in states if s["state"] in REACHABLE_STATES)
        # Rounded down like the pages: 100 means that not one check was missed.
        pct    = math.floor(up * 10000 / total) / 100
        rtts   = [s["rtt_ms"] for s in states if s["rtt_ms"] is not None and s["rtt_ms"] >= 0]
        return jsonify({
            "ip":          ip,
            "hours":       hours,
            "uptime_pct":  pct,
            "samples":     total,
            "avg_rtt_ms":  round(sum(rtts) / len(rtts), 2) if rtts else None,
            "history":     states,
        })

    @app.route("/speed-history")
    def speed_history():
        hours = _hours(168)
        points = store.query_speed_test_history(hours=hours)
        return jsonify([
            {
                "ts":            p.ts,
                "download_mbps": p.download_mbps,
                "upload_mbps":   p.upload_mbps,
                "ping_ms":       p.ping_ms,
                "server":        p.server_name,
            }
            for p in points
        ])

    @app.route("/grade")
    def grade():
        result = store.query_last_grade()
        if result is None:
            return jsonify({"grade": None, "score": None, "verdict": None, "ts": None})
        return jsonify(result)

    @app.route("/dashboard")
    def dashboard():
        from modules.web_dashboard import build_html
        key = get_stored_api_key()
        html = build_html(api_key=key)
        return html, 200, {"Content-Type": "text/html; charset=utf-8"}

    # ── Service diagnostics endpoints ─────────────────────────────────────────

    @app.route("/service-catalog")
    def service_catalog():
        from modules.service_diagnostics import SERVICE_CATALOG
        return jsonify([
            {
                "id":       e.id,
                "name":     e.name,
                "category": e.category,
            }
            for e in SERVICE_CATALOG.values()
        ])

    @app.route("/service-diagnostics/<service_id>")
    def service_diagnostics(service_id: str):
        from modules.service_diagnostics import DiagnosticEngine, SERVICE_CATALOG
        if service_id not in SERVICE_CATALOG:
            return jsonify({"error": f"Unknown service '{service_id}'"}), 404
        do_trace = request.args.get("traceroute", "false").lower() == "true"
        engine = DiagnosticEngine()
        try:
            r = engine.run(service_id, traceroute=do_trace)
        except Exception:
            return jsonify({"error": "Diagnostic run failed"}), 500  # lgtm[py/stack-trace-exposure] — fixed message, no stack trace in response
        return jsonify({
            "service_id":    r.service_id,
            "service_name":  r.service_name,
            "ts":            r.ts,
            "failure_layer": r.failure_layer,
            "summary":       r.summary,
            "confidence":    r.confidence,
            "layers": {
                "dns":          {"passed": r.dns.passed,          "detail": r.dns.detail},
                "reachability": {"passed": r.reachability.passed, "detail": r.reachability.detail},
                "latency":      {"passed": r.latency.passed,      "detail": r.latency.detail},
                "path":         {"passed": r.path.passed,         "detail": r.path.detail},
            },
            "dns_probes": [
                {"hostname": p.hostname, "ipv4": p.ipv4, "ipv6": p.ipv6,
                 "rtt_ms": p.rtt_ms, "error": p.error}
                for p in r.dns_probes
            ],
            "tcp_probes": [
                {"host": p.host, "port": p.port, "up": p.up,
                 "rtt_ms": p.rtt_ms, "error": p.error}
                for p in r.tcp_probes
            ],
            "https_probes": [
                {"url": p.url, "up": p.up, "status_code": p.status_code,
                 "rtt_ms": p.rtt_ms, "error": p.error}
                for p in r.https_probes
            ],
            "icmp": (
                {
                    "min_ms":    r.icmp_result.min_ms,
                    "avg_ms":    r.icmp_result.avg_ms,
                    "max_ms":    r.icmp_result.max_ms,
                    "loss_pct":  r.icmp_result.loss_pct,
                    "jitter_ms": r.icmp_result.jitter_ms,
                }
                if r.icmp_result else None
            ),
            "trace": (
                {
                    "hop_count": r.trace.hop_count,
                    "reached":   r.trace.reached,
                    "anomalies": r.trace.anomalies,
                    "hops": [
                        {"hop": h.hop, "ip": h.ip, "rtt_ms": h.rtt_ms}
                        for h in r.trace.hops
                    ],
                }
                if r.trace else None
            ),
        })

    return app


# â"€â"€ Server runner (called from worker thread) â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€â"€

def run_server(
    store: MetricStore,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> None:
    """
    Start the production WSGI server (waitress). Falls back to the Flask
    development server if waitress is not installed. Blocking call -- run
    from a daemon thread.
    """
    import logging

    logging.getLogger("werkzeug").setLevel(logging.ERROR)

    app = create_app(store)
    try:
        from waitress import serve  # type: ignore
        serve(app, host=host, port=port, threads=4)
    except ImportError:
        app.run(host=host, port=port, debug=False, use_reloader=False, threaded=True)


