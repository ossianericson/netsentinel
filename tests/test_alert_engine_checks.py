"""Tests for modules/alert_engine_checks.py — _AlertChecksMixin."""


# ── Import tests ──────────────────────────────────────────────────────────────

def test_import_mixin():
    from modules.alert_engine_checks import _AlertChecksMixin
    assert _AlertChecksMixin is not None


def test_mixin_methods_present():
    from modules.alert_engine_checks import _AlertChecksMixin
    assert hasattr(_AlertChecksMixin, "evaluate_cert_checks")
    assert hasattr(_AlertChecksMixin, "evaluate_service_checks")


# ── Behavioural tests via AlertEngine ────────────────────────────────────────

def test_evaluate_cert_checks_no_results():
    """evaluate_cert_checks returns empty list when given no cert results."""
    from modules.alert_engine import AlertEngine, AlertRule
    engine = AlertEngine(rules=[
        AlertRule(name="cert_test", rule_type="CERT_EXPIRY", threshold_days=30)
    ])
    fired = engine.evaluate_cert_checks([])
    assert fired == []


def test_evaluate_cert_checks_fires_expiry():
    """evaluate_cert_checks fires when days_remaining < threshold_days."""
    from modules.alert_engine import AlertEngine, AlertRule
    engine = AlertEngine(rules=[
        AlertRule(name="cert_test", rule_type="CERT_EXPIRY", threshold_days=30, cooldown_s=0)
    ])
    results = [{"host": "example.com", "port": 443, "days_remaining": 5, "is_expired": False, "error": None}]
    fired = engine.evaluate_cert_checks(results)
    assert len(fired) == 1
    assert fired[0].rule_type == "CERT_EXPIRY"
    assert fired[0].host == "example.com:443"


def test_evaluate_cert_checks_no_fire_when_ok():
    """evaluate_cert_checks does not fire when cert is healthy."""
    from modules.alert_engine import AlertEngine, AlertRule
    engine = AlertEngine(rules=[
        AlertRule(name="cert_test", rule_type="CERT_EXPIRY", threshold_days=30, cooldown_s=0)
    ])
    results = [{"host": "example.com", "port": 443, "days_remaining": 60, "is_expired": False, "error": None}]
    fired = engine.evaluate_cert_checks(results)
    assert fired == []


def test_evaluate_cert_checks_expired():
    """evaluate_cert_checks fires CERT_EXPIRED when is_expired=True."""
    from modules.alert_engine import AlertEngine, AlertRule
    engine = AlertEngine(rules=[
        AlertRule(name="cert_expired", rule_type="CERT_EXPIRED", cooldown_s=0)
    ])
    results = [{"host": "old.example.com", "port": 443, "days_remaining": 0, "is_expired": True, "error": None}]
    fired = engine.evaluate_cert_checks(results)
    assert len(fired) == 1
    assert fired[0].severity == "CRITICAL"


def test_evaluate_service_checks_no_results():
    """evaluate_service_checks returns empty list when given no results."""
    from modules.alert_engine import AlertEngine, AlertRule
    engine = AlertEngine(rules=[
        AlertRule(name="svc_test", rule_type="SERVICE_DOWN")
    ])
    fired = engine.evaluate_service_checks([])
    assert fired == []


def test_evaluate_service_checks_fires_down():
    """evaluate_service_checks fires CRITICAL only after 3 consecutive failed checks."""
    from modules.alert_engine import AlertEngine, AlertRule
    engine = AlertEngine(rules=[
        AlertRule(name="svc_test", rule_type="SERVICE_DOWN", cooldown_s=0)
    ])
    results = [{"host": "192.168.1.1", "port": 80, "up": False, "label": "Web server", "error": None}]
    assert engine.evaluate_service_checks(results) == []
    assert engine.evaluate_service_checks(results) == []
    fired = engine.evaluate_service_checks(results)
    assert len(fired) == 1
    assert fired[0].rule_type == "SERVICE_DOWN"
    assert fired[0].severity == "CRITICAL"


def test_evaluate_service_checks_single_blip_does_not_fire():
    """A single failed check must not fire CRITICAL immediately.

    Regression test: a target that was never reachable (e.g. a bogus
    localhost:443 monitor added by mistake) used to alert CRITICAL on its
    very first check and then every cooldown forever, indistinguishable from
    a real outage. The grace period must absorb a lone blip."""
    from modules.alert_engine import AlertEngine, AlertRule
    engine = AlertEngine(rules=[
        AlertRule(name="svc_test", rule_type="SERVICE_DOWN", cooldown_s=0)
    ])
    results = [{"host": "10.0.0.9", "port": 443, "up": False, "label": "bogus", "error": None}]
    fired = engine.evaluate_service_checks(results)
    assert fired == []


def test_evaluate_service_checks_streak_resets_on_success():
    """A recovery before the grace period elapses resets the failure streak."""
    from modules.alert_engine import AlertEngine, AlertRule
    engine = AlertEngine(rules=[
        AlertRule(name="svc_test", rule_type="SERVICE_DOWN", cooldown_s=0)
    ])
    down = [{"host": "192.168.1.1", "port": 80, "up": False, "label": "Web", "error": None}]
    up = [{"host": "192.168.1.1", "port": 80, "up": True, "label": "Web", "error": None}]

    engine.evaluate_service_checks(down)
    engine.evaluate_service_checks(down)
    engine.evaluate_service_checks(up)  # recovers before streak reaches 3 -> resets

    fired = engine.evaluate_service_checks(down)  # streak restarts at 1
    assert fired == []


def test_evaluate_service_checks_resolution():
    """evaluate_service_checks emits a HEALTHY resolution when service recovers."""
    from modules.alert_engine import AlertEngine, AlertRule
    engine = AlertEngine(rules=[
        AlertRule(name="svc_test", rule_type="SERVICE_DOWN", cooldown_s=0)
    ])
    # Mark service as previously down
    engine._service_down_since["192.168.1.1:80"] = 1000

    results = [{"host": "192.168.1.1", "port": 80, "up": True, "label": "Web server", "error": None}]
    fired = engine.evaluate_service_checks(results)
    assert len(fired) == 1
    assert fired[0].is_resolution is True
    assert fired[0].severity == "HEALTHY"


def test_cert_checks_skips_on_error():
    """evaluate_cert_checks skips entries with error set."""
    from modules.alert_engine import AlertEngine, AlertRule
    engine = AlertEngine(rules=[
        AlertRule(name="cert_test", rule_type="CERT_EXPIRY", threshold_days=30, cooldown_s=0)
    ])
    results = [{"host": "down.example.com", "port": 443, "days_remaining": 5, "is_expired": False, "error": "timeout"}]
    fired = engine.evaluate_cert_checks(results)
    assert fired == []


# ── evaluate_baseline_metrics (Sprint 3 — BASELINE_DROP) ─────────────────────

def test_mixin_has_evaluate_baseline_metrics():
    from modules.alert_engine_checks import _AlertChecksMixin
    assert hasattr(_AlertChecksMixin, "evaluate_baseline_metrics")


def test_evaluate_baseline_metrics_no_drop():
    """A current speed close to typical does not fire."""
    from modules.alert_engine import AlertEngine, AlertRule
    engine = AlertEngine(rules=[
        AlertRule(name="speed_test", rule_type="BASELINE_DROP", cooldown_s=0)
    ])
    fired = engine.evaluate_baseline_metrics(730.0, [740.0, 735.0, 742.0, 745.0])
    assert fired == []


def test_evaluate_baseline_metrics_fires_on_severe_drop():
    """A >50% drop vs. the rolling median fires — the 740->94 Mbps incident case."""
    from modules.alert_engine import AlertEngine, AlertRule
    engine = AlertEngine(rules=[
        AlertRule(name="speed_test", rule_type="BASELINE_DROP", cooldown_s=0)
    ])
    fired = engine.evaluate_baseline_metrics(94.0, [740.0, 735.0, 742.0, 745.0])
    assert len(fired) == 1
    assert fired[0].rule_type == "BASELINE_DROP"
    assert fired[0].severity == "CRITICAL"
    assert "94" in fired[0].message
    assert fired[0].cta_page == "Speed Test"


def test_evaluate_baseline_metrics_respects_min_samples():
    """Fewer than min_samples prior tests → no false positive."""
    from modules.alert_engine import AlertEngine, AlertRule
    engine = AlertEngine(rules=[
        AlertRule(name="speed_test", rule_type="BASELINE_DROP", min_samples=4, cooldown_s=0)
    ])
    fired = engine.evaluate_baseline_metrics(94.0, [740.0, 735.0])
    assert fired == []


def test_evaluate_baseline_metrics_respects_cooldown():
    """Repeated drops within cooldown fire at most once."""
    from modules.alert_engine import AlertEngine, AlertRule
    engine = AlertEngine(rules=[
        AlertRule(name="speed_test", rule_type="BASELINE_DROP", cooldown_s=3600)
    ])
    prior = [740.0, 735.0, 742.0, 745.0]
    first = engine.evaluate_baseline_metrics(94.0, prior)
    second = engine.evaluate_baseline_metrics(90.0, prior)
    assert len(first) == 1
    assert second == []


def test_evaluate_baseline_metrics_disabled_rule_does_not_fire():
    from modules.alert_engine import AlertEngine, AlertRule
    engine = AlertEngine(rules=[
        AlertRule(name="speed_test", rule_type="BASELINE_DROP", cooldown_s=0, enabled=False)
    ])
    fired = engine.evaluate_baseline_metrics(94.0, [740.0, 735.0, 742.0, 745.0])
    assert fired == []


# ── evaluate_baseline_metrics + modem SINR (V6 Sprint 5.2 — radio vs. ISP) ────

def test_evaluate_baseline_metrics_blames_radio_when_sinr_also_dropped():
    """A severe speed drop that coincides with a SINR baseline drop should be
    attributed to the radio link, not the ISP."""
    from modules.alert_engine import AlertEngine, AlertRule
    engine = AlertEngine(rules=[
        AlertRule(name="speed_test", rule_type="BASELINE_DROP", min_samples=4, cooldown_s=0)
    ])
    prior_sinr = [18.0, 19.0, 17.5, 18.5, 19.5, 18.0, 17.0, 18.2, 19.1, 18.8,
                  17.9, 18.3, 19.0, 18.6, 17.7, 18.4, 19.2, 18.1, 17.6, 18.9]
    fired = engine.evaluate_baseline_metrics(
        94.0, [740.0, 735.0, 742.0, 745.0],
        current_sinr=1.0, prior_sinr=prior_sinr,
    )
    assert len(fired) == 1
    assert "radio" in fired[0].message.lower()
    assert "not your isp" in fired[0].message.lower()


def test_evaluate_baseline_metrics_blames_isp_when_sinr_is_normal():
    """A severe speed drop with a healthy/absent SINR reading keeps the normal
    ISP-oriented message unchanged."""
    from modules.alert_engine import AlertEngine, AlertRule
    engine = AlertEngine(rules=[
        AlertRule(name="speed_test", rule_type="BASELINE_DROP", cooldown_s=0)
    ])
    fired = engine.evaluate_baseline_metrics(94.0, [740.0, 735.0, 742.0, 745.0])
    assert len(fired) == 1
    assert "radio" not in fired[0].message.lower()


# ── 3d: the scheduled drop check compares like with like ─────────────────────

def _telenor_and_telia_history():
    # Telenor ~100 Mbps (4 tests) and Telia ~400 Mbps (4 tests), newest first.
    downloads = [400.0, 101.0, 405.0, 99.0, 398.0, 102.0, 402.0, 100.0]
    servers = ["Telia Sweden AB", "Telenor AB"] * 4
    return downloads, servers


def test_baseline_drop_compares_against_the_same_server_once_it_has_enough_tests():
    """95 Mbps on Telenor is normal for Telenor; against all servers (median ~250) it
    would read as a 62 % drop."""
    from modules.alert_engine import AlertEngine, AlertRule
    engine = AlertEngine(rules=[AlertRule(name="speed_test", rule_type="BASELINE_DROP", cooldown_s=0)])
    downloads, servers = _telenor_and_telia_history()
    assert engine.evaluate_baseline_metrics(95.0, downloads) != []   # today's all-server check
    fired = engine.evaluate_baseline_metrics(95.0, downloads, server_name="Telenor AB",
                                             prior_servers=servers)
    assert fired == []


def test_baseline_drop_on_the_same_server_names_it():
    from modules.alert_engine import AlertEngine, AlertRule
    engine = AlertEngine(rules=[AlertRule(name="speed_test", rule_type="BASELINE_DROP", cooldown_s=0)])
    downloads, servers = _telenor_and_telia_history()
    fired = engine.evaluate_baseline_metrics(120.0, downloads, server_name="Telia Sweden AB",
                                             prior_servers=servers)
    assert len(fired) == 1
    assert "your usual ~401 Mbps on Telia Sweden AB" in fired[0].message


def test_baseline_drop_keeps_every_server_below_the_rules_min_samples():
    """3 tests on the server is enough for the page's rank, but the drop check needs
    min_samples (4) — below that it keeps today's all-server comparison."""
    from modules.alert_engine import AlertEngine, AlertRule
    engine = AlertEngine(rules=[AlertRule(name="speed_test", rule_type="BASELINE_DROP", cooldown_s=0)])
    downloads = [400.0, 101.0, 405.0, 99.0, 398.0, 102.0, 402.0]
    servers = ["Telia Sweden AB", "Telenor AB"] * 3 + ["Telia Sweden AB"]
    fired = engine.evaluate_baseline_metrics(95.0, downloads, server_name="Telenor AB",
                                             prior_servers=servers)
    assert len(fired) == 1
    assert " on Telenor AB" not in fired[0].message
