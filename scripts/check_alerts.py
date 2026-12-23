"""Run a risk-score-change alert check. Entry point for scheduling (cron).

    python scripts/check_alerts.py           # normal check (quiet if nothing moved)
    python scripts/check_alerts.py --demo     # force one hub to cross the threshold

Cron example (every 6 hours):
    0 */6 * * * cd <repo> && .venv/bin/python scripts/check_alerts.py
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import alerts
from app.config import ALERT_THRESHOLD
from app.db import store

_DEMO_HUB = "denver"
_DEMO_DROP = 20.0  # points to lower the baseline by, guaranteeing a change


def _inject_demo_baseline() -> None:
    """Demo aid (NOT normal operation): lower one hub's stored baseline so the
    next real re-score registers a large upward change and fires an alert."""
    store.init_db()
    latest = store.latest_score(_DEMO_HUB)
    if not latest:
        print("Run scripts/seed.py first to create a baseline.")
        sys.exit(1)
    detail = {k: latest[k] for k in ("hazards", "band", "hub", "metrics",
                                     "breakdown", "top_hazards", "window")
              if k in latest}
    detail["overall"] = round(latest["overall"] - _DEMO_DROP, 1)
    detail["hazards"] = {**latest["hazards"],
                         "winter": max(0.0, latest["hazards"]["winter"] - _DEMO_DROP)}
    store.save_score(_DEMO_HUB, detail["overall"], latest["band"], detail)
    print(f"[demo] Lowered {_DEMO_HUB} baseline to {detail['overall']} "
          f"(was {latest['overall']}).")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    demo = "--demo" in sys.argv
    if demo:
        _inject_demo_baseline()

    print(f"Checking for WDRS changes >= {ALERT_THRESHOLD} points...\n")
    result = alerts.check_alerts()

    if result["count"] == 0:
        print("No hubs crossed the alert threshold.")
    else:
        print(f"\n{result['count']} alert(s)"
              f"{' — webhook posted' if result['webhook_configured'] else ' (console only)'}.")


if __name__ == "__main__":
    main()
