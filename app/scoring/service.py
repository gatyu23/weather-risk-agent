"""High-level hub operations backed by stored scores.

Reads the latest computed scores from SQLite (populated by scripts/seed.py). If a
hub has no stored score yet, it is scored live as a fallback. These functions are
the shared backend for the agent tools, the REST API, and the eval runner — one
deterministic source of truth.
"""
from __future__ import annotations

from app.config import HAZARDS, hubs_by_id
from app.db import store
from app.scoring import engine, query


def _ensure_scored(hub_id: str) -> dict:
    cached = store.latest_score(hub_id)
    if cached:
        return cached
    hub = hubs_by_id()[hub_id]
    result = engine.score_hub(hub)
    store.save_score(hub_id, result["overall"], result["band"], result)
    return store.latest_score(hub_id)


def _all_scored() -> list[dict]:
    scores = store.all_latest_scores()
    if scores:
        return scores
    # Fallback: score everything live (first run before seeding).
    for hub_id in hubs_by_id():
        _ensure_scored(hub_id)
    return store.all_latest_scores()


def list_hubs() -> list[dict]:
    return [
        {"id": h["id"], "name": h["name"], "region": h["region"],
         "coastal": bool(h["coastal"])}
        for h in hubs_by_id().values()
    ]


def rank_hubs(region: str | None = None, hazard: str | None = None,
              limit: int | None = None) -> dict:
    scored = _all_scored()
    if region:
        scored = [s for s in scored if s["region"].lower() == region.lower()]

    def key(s: dict) -> float:
        return s["hazards"][hazard] if hazard else s["overall"]

    scored.sort(key=key, reverse=True)
    if limit:
        scored = scored[:limit]

    ranking = []
    for rank, s in enumerate(scored, 1):
        ranking.append({
            "rank": rank,
            "hub_id": s["id"],
            "name": s["name"],
            "region": s["region"],
            "score": round(key(s), 1),
            "overall": s["overall"],
            "band": s["band"],
            "top_hazards": s["top_hazards"][:2],
        })
    return {
        "basis": hazard or "overall",
        "region": region or "all regions",
        "count": len(ranking),
        "ranking": ranking,
    }


def _hazard_detail(s: dict, hazards: list[str]) -> dict:
    out = {}
    for h in hazards:
        br = s["breakdown"][h]
        out[h] = {
            "score": br["score"],
            "top_drivers": [
                {"label": c["label"], "raw": c["raw"]}
                for c in br["contributions"][:2]
            ],
        }
    return out


def compare_hubs(hub_a: str, hub_b: str,
                 hazards: list[str] | None = None) -> dict:
    hazards = hazards or HAZARDS
    a, b = _ensure_scored(hub_a), _ensure_scored(hub_b)
    out = {"hazards_compared": hazards, "hubs": {}}
    for hub_id, s in ((hub_a, a), (hub_b, b)):
        out["hubs"][hub_id] = {
            "name": s["hub"]["name"],
            "region": s["hub"]["region"],
            "overall": s["overall"],
            "band": s["band"],
            "hazard_scores": {h: s["hazards"][h] for h in hazards},
            "detail": _hazard_detail(s, hazards),
        }
    # Per-hazard winner for a crisp comparison.
    verdict = {}
    for h in hazards + ["overall"]:
        va = a["overall"] if h == "overall" else a["hazards"][h]
        vb = b["overall"] if h == "overall" else b["hazards"][h]
        verdict[h] = hub_a if va > vb else hub_b if vb > va else "tie"
    out["higher_risk_by"] = verdict
    return out


def explain_hub(hub_id: str) -> dict:
    s = _ensure_scored(hub_id)
    drivers = []
    for h in s["top_hazards"]:
        br = s["breakdown"][h]
        for c in br["contributions"]:
            drivers.append({
                "hazard": h,
                "label": c["label"],
                "raw": c["raw"],
                "normalized": c["normalized"],
                "contribution": c["weighted"],
            })
    drivers.sort(key=lambda d: d["contribution"], reverse=True)
    return {
        "hub": s["hub"]["name"],
        "region": s["hub"]["region"],
        "overall": s["overall"],
        "band": s["band"],
        "hazard_scores": s["hazards"],
        "top_hazards": s["top_hazards"],
        "key_drivers": drivers[:5],
        "window": s.get("window"),
    }


def get_metric(hub_id: str, metric: str, period: str = "last_year") -> dict:
    hub = hubs_by_id()[hub_id]
    return query.period_metric(hub, metric, period)
