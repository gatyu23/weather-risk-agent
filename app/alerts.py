"""Risk-score-change alerts (assignment bonus).

Re-scores every hub, compares each hub's new overall WDRS against its previously
stored score, and fires an alert when the move is large enough. Delivery is a
generic JSON webhook (Slack/Discord/any receiver); with no webhook configured it
logs to the console, so it runs with zero external setup.

The diff is a pure function (`diff_scores`) separated from all I/O, so the alert
logic is unit-testable offline.
"""
from __future__ import annotations

import json
import logging

import httpx

from app.config import ALERT_THRESHOLD, ALERT_WEBHOOK_URL, HAZARDS, load_hubs
from app.db import store
from app.scoring import engine

log = logging.getLogger("alerts")


def _top_hazard_change(old: dict, new: dict) -> dict | None:
    """The hazard whose sub-score moved most between two score results."""
    old_h, new_h = old.get("hazards", {}), new.get("hazards", {})
    if not old_h or not new_h:
        return None
    hazard = max(HAZARDS, key=lambda h: abs(new_h.get(h, 0) - old_h.get(h, 0)))
    return {
        "hazard": hazard,
        "old": round(old_h.get(hazard, 0), 1),
        "new": round(new_h.get(hazard, 0), 1),
    }


def diff_scores(previous: dict, current: dict, threshold: float) -> list[dict]:
    """Pure: alerts for hubs whose overall WDRS moved by >= threshold.

    `previous` / `current` map hub_id -> a score result dict (as stored by
    store.save_score, i.e. with `overall`, `band`, `hazards`, `hub`). Hubs absent
    from `previous` (never scored before) produce no alert.
    """
    alerts = []
    for hub_id, new in current.items():
        old = previous.get(hub_id)
        if not old:
            continue
        delta = round(new["overall"] - old["overall"], 1)
        if abs(delta) < threshold:
            continue
        alerts.append({
            "hub_id": hub_id,
            "name": new.get("hub", {}).get("name", hub_id),
            "old_overall": old["overall"],
            "new_overall": new["overall"],
            "delta": delta,
            "direction": "up" if delta > 0 else "down",
            "old_band": old.get("band"),
            "new_band": new.get("band"),
            "top_hazard_change": _top_hazard_change(old, new),
        })
    alerts.sort(key=lambda a: abs(a["delta"]), reverse=True)
    return alerts


def _dispatch(alerts: list[dict], webhook_url: str) -> bool:
    """Send alerts to the webhook if configured, else log to console. Never raises.
    Returns True if a webhook POST succeeded."""
    if not alerts:
        log.info("Alert check: no hubs crossed the threshold.")
        return False

    for a in alerts:
        thc = a["top_hazard_change"]
        extra = f" (mainly {thc['hazard']} {thc['old']}->{thc['new']})" if thc else ""
        log.warning("ALERT %s: WDRS %s -> %s (%+.1f, %s->%s)%s",
                    a["name"], a["old_overall"], a["new_overall"], a["delta"],
                    a["old_band"], a["new_band"], extra)

    if not webhook_url:
        return False
    payload = {"event": "hub_risk_score_change", "count": len(alerts),
               "alerts": alerts}
    try:
        with httpx.Client(timeout=httpx.Timeout(15.0)) as client:
            resp = client.post(webhook_url, json=payload)
            resp.raise_for_status()
        log.info("Posted %d alert(s) to webhook.", len(alerts))
        return True
    except httpx.HTTPError as exc:
        log.error("Webhook delivery failed: %s", exc)
        return False


def check_alerts(threshold: float | None = None,
                 webhook_url: str | None = None,
                 dispatch: bool = True) -> dict:
    """Re-score all hubs, diff against their previously stored scores, and alert.

    Returns {count, threshold, webhook_configured, alerts:[...]}.
    """
    threshold = ALERT_THRESHOLD if threshold is None else threshold
    webhook_url = ALERT_WEBHOOK_URL if webhook_url is None else webhook_url

    hubs = load_hubs()
    # Snapshot the previous latest score per hub BEFORE re-scoring.
    previous = {h["id"]: store.latest_score(h["id"]) for h in hubs}

    current = {}
    for hub in hubs:
        result = engine.score_hub(hub)
        store.save_score(hub["id"], result["overall"], result["band"], result)
        current[hub["id"]] = result

    alerts = diff_scores(previous, current, threshold)
    if dispatch:
        _dispatch(alerts, webhook_url)

    return {
        "count": len(alerts),
        "threshold": threshold,
        "webhook_configured": bool(webhook_url),
        "alerts": alerts,
    }


if __name__ == "__main__":  # pragma: no cover
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    print(json.dumps(check_alerts(), indent=2))
