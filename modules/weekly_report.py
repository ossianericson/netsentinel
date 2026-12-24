"""
modules/weekly_report.py — Weekly network narrative for the home page (S8-3).

Builds the plain-English bullet list shown on the home page "Your Network
Last Week" card. Reuses the same MetricStore queries as digest_builder.py
and traffic_insights.py — no new persisted data, no PyQt imports.
"""
from __future__ import annotations

from typing import List, Optional, TYPE_CHECKING

from modules.network_log_writer import format_uptime
from modules.uptime_summary import average_uptime, internet_uptime

if TYPE_CHECKING:
    from modules.metric_store import MetricStore

_WEEK_HOURS = 168.0
#: Less monitoring than this says nothing about a week (first-run plan A3).
_MIN_MONITORED_HOURS = 24.0


def build_weekly_report_bullets(
    store: "MetricStore", plan_speed_mbps: float = 0.0,
) -> List[str]:
    """Return up to four plain-English bullets summarising the last 7 days.

    Empty until 24 hours of them were really monitored.
    """
    try:
        monitored = float(store.query_monitored_hours(_WEEK_HOURS))
    except Exception:
        return []
    if monitored < _MIN_MONITORED_HOURS:
        return []
    bullets = [
        _uptime_bullet(store, monitored),
        _speed_bullet(store, plan_speed_mbps),
        _new_devices_bullet(store),
        _usage_bullet(store),
    ]
    return [b for b in bullets if b]


def _uptime_bullet(store, monitored_hours: float) -> Optional[str]:
    try:
        rows = store.query_uptime_table(hours_list=[_WEEK_HOURS])
    except Exception:
        return None
    # Whether the internet worked is what a person asks. The average of all devices read "93.9%
    # uptime" because the phones had slept; it stays for a PC that checks no internet address.
    internet = internet_uptime(rows, _WEEK_HOURS)
    devices = average_uptime(rows, _WEEK_HOURS)
    if internet is None and devices is None:
        return None
    total = round(min(monitored_hours, _WEEK_HOURS))
    days, hours = total // 24, total % 24
    span = f"{days} day{'s' if days != 1 else ''}"
    if hours:
        span += f" {hours} hour{'s' if hours != 1 else ''}"
    if internet is not None:
        return f"Your internet was up {format_uptime(internet)} of the {span} NetSentinel was monitoring"
    return f"{format_uptime(devices)} uptime of your devices over the {span} NetSentinel was monitoring"


def _speed_bullet(store, plan_speed_mbps: float) -> Optional[str]:
    try:
        rows = store.query_speed_test_history(hours=_WEEK_HOURS, limit=200)
    except Exception:
        return None
    if not rows:
        return None
    avg_dl = sum(r.download_mbps or 0.0 for r in rows) / len(rows)
    text = f"Speed averaged {avg_dl:.0f} Mbps"
    if plan_speed_mbps > 0:
        text += f" (plan: {plan_speed_mbps:.0f} Mbps)"
    return text


def _new_devices_bullet(store) -> Optional[str]:
    try:
        joined = store.query_device_events(hours=_WEEK_HOURS, event_types=["JOINED"])
    except Exception:
        return None
    n = len(joined)
    if n == 0:
        return "No new devices joined this week."
    return f"{n} new device{'s' if n != 1 else ''} joined"


def _usage_bullet(store) -> Optional[str]:
    try:
        from modules.traffic_insights import format_bytes
        totals = store.query_app_traffic_category_totals(hours=_WEEK_HOURS)
    except Exception:
        return None
    if not totals:
        return None
    total_bytes = sum(totals.values())
    if total_bytes == 0:
        return None
    dominant_category, dominant_bytes = max(totals.items(), key=lambda kv: kv[1])
    dominant_pct = (dominant_bytes / total_bytes) * 100.0
    return (
        f"Household used {format_bytes(total_bytes)} "
        f"— {dominant_category.lower()} was {dominant_pct:.0f}%"
    )
