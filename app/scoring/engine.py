"""Deterministic Weather Disruption Risk Score (WDRS) engine.

Turns raw metrics into normalized 0-100 sub-scores per hazard and a weighted
overall score. This is the system's source of truth for every number the agent
reports — the LLM never computes or invents these values.

Scoring is a pure function of (metrics, config), so results are reproducible and
every score can be fully explained by its contributing metrics.
"""
from __future__ import annotations

from datetime import date

from app.config import (
    HAZARD_WEIGHTS,
    HAZARDS,
    HISTORY_YEARS,
    SCORING_MODEL,
    WINDOW_END,
    WINDOW_START,
    risk_band,
)
from app.data import open_meteo
from app.scoring.kpi import extract_metrics


def linear_norm(value: float, lo: float, hi: float) -> float:
    """Map value to 0-100 along a linear ramp from lo->0 to hi->100, clamped."""
    if hi == lo:
        return 0.0
    pct = (value - lo) / (hi - lo) * 100.0
    return round(max(0.0, min(100.0, pct)), 1)


def score_hazard(hazard: str, metrics: dict) -> dict:
    """Compute one hazard sub-score and its metric-by-metric contributions."""
    spec = SCORING_MODEL[hazard]
    contributions = []
    subtotal = 0.0
    for metric, cfg in spec.items():
        raw = metrics[metric]
        norm = linear_norm(raw, cfg["lo"], cfg["hi"])
        weighted = norm * cfg["weight"]
        subtotal += weighted
        contributions.append(
            {
                "metric": metric,
                "label": cfg["label"],
                "raw": raw,
                "normalized": norm,
                "weight": cfg["weight"],
                "weighted": round(weighted, 1),
            }
        )
    # Contributions sorted by impact so "why" explanations lead with top drivers.
    contributions.sort(key=lambda c: c["weighted"], reverse=True)
    return {"score": round(subtotal, 1), "contributions": contributions}


def score_from_metrics(metrics: dict) -> dict:
    """Full WDRS result from a metrics dict (no I/O)."""
    hazards = {h: score_hazard(h, metrics) for h in HAZARDS}
    overall = round(sum(hazards[h]["score"] * HAZARD_WEIGHTS[h] for h in HAZARDS), 1)
    # Rank hazards by their contribution to the overall score.
    drivers = sorted(
        HAZARDS, key=lambda h: hazards[h]["score"] * HAZARD_WEIGHTS[h], reverse=True
    )
    return {
        "overall": overall,
        "band": risk_band(overall),
        "hazards": {h: hazards[h]["score"] for h in HAZARDS},
        "hazard_weights": HAZARD_WEIGHTS,
        "top_hazards": drivers,
        "breakdown": hazards,
        "metrics": metrics,
    }


def score_hub(hub: dict,
              start: date = WINDOW_START,
              end: date = WINDOW_END,
              years: int = HISTORY_YEARS) -> dict:
    """Fetch data (cache-first) and compute a hub's full WDRS result."""
    archive = open_meteo.fetch_archive(hub, start, end)
    flood = open_meteo.fetch_flood(hub, start, end)
    metrics = extract_metrics(hub, archive, flood, years)
    result = score_from_metrics(metrics)
    result["hub"] = {k: hub[k] for k in ("id", "name", "region", "coastal")}
    result["window"] = {"start": start.isoformat(), "end": end.isoformat(),
                        "years": years}
    return result
