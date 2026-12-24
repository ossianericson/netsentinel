"""What the user reads about the network in every place that says it: the device count, the
verdict and the open alerts (RULE-SURF3).

One reader for tests/_one_truth_child.py and tools/first_run_walk.py, so that a place added
here is checked by both. Only for a window that has devices: before the first scan these
places show a dash.
"""
from __future__ import annotations


def seen(dash) -> dict:
    """What the user reads on each surface."""
    home, over = dash._home_page, dash._overview_page
    return {
        "count": {
            "home":       home._devices_card._val_lbl.text(),
            "home_hero":  home._hero_title.text().split()[0],
            "dash_tile":  f'{over._tiles["device_count"]._count_lbl._target:g}',
            "dash_pill":  over._hero_devices.text().split(":")[1].split()[0],
            "status_bar": dash._pulse_devices_lbl.text().split()[1],
            "devices":    dash._kpi_nodes_val.text(),
        },
        "verdict": {
            "header": dash._verdict_badge.text().split(maxsplit=1)[1],
            "home":   home._health_card._headline_lbl.text().split(" — ")[0],
            "quick":  dash._verdict_headline().split(" — ")[0],
        },
        "alerts": {
            "dash_pill":  over._hero_alerts.text().split(":")[1].strip(),
            "status_bar": (dash._pulse_alerts_lbl.text().split()[-1]
                           if not dash._pulse_alerts_lbl.isHidden() else "0"),
            "home_rows":  str(home._ac_alert_rows_lay.count()),
        },
        "internet": {
            "status_bar": "down" if "Offline" in dash._pulse_online_lbl.text() else "up",
            "home":       "down" if _names_an_outage(home._health_card._headline_lbl.text()) else "up",
            "quick":      "down" if _names_an_outage(dash._verdict_headline()) else "up",
            "stability":  "down" if "No internet" in home._stability_card._status_lbl.text() else "up",
        },
    }


def _names_an_outage(headline: str) -> bool:
    return "no internet connection" in headline or "not connected to a router" in headline


def disagreements(values: dict) -> list[str]:
    """One line for each question that has more than one answer in ``seen()``'s result."""
    return [f"{question}: " + ", ".join(f"{place} says {text}" for place, text in places.items())
            for question, places in values.items() if len(set(places.values())) > 1]
