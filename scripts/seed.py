"""Seed the database: init schema, fetch weather for every hub, compute & store
scores. Run this once before starting the API (safe to re-run; it refreshes).

    python scripts/seed.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import HISTORY_YEARS, WINDOW_END, WINDOW_START, load_hubs
from app.db import store
from app.scoring import engine


def main() -> None:
    print(f"Scoring window: {WINDOW_START} -> {WINDOW_END} ({HISTORY_YEARS} yrs)\n")
    store.init_db()
    hubs = load_hubs()
    results = []
    for hub in hubs:
        print(f"  fetching + scoring {hub['name']:<18} ...", end=" ", flush=True)
        result = engine.score_hub(hub)
        store.save_score(hub["id"], result["overall"], result["band"], result)
        results.append(result)
        print(f"WDRS={result['overall']:>5}  ({result['band']})")

    print("\nRanked by overall Weather Disruption Risk Score:\n")
    results.sort(key=lambda r: r["overall"], reverse=True)
    print(f"  {'#':>2}  {'Hub':<18} {'WDRS':>6}  {'Band':<9} Top hazards")
    for i, r in enumerate(results, 1):
        top = ", ".join(r["top_hazards"][:2])
        print(f"  {i:>2}  {r['hub']['name']:<18} {r['overall']:>6}  "
              f"{r['band']:<9} {top}")
    print(f"\nDone. {len(results)} hubs scored and stored in {store.DB_PATH}.")


if __name__ == "__main__":
    main()
