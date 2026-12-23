"""Central configuration: paths, LLM settings, and the deterministic scoring model.

Everything about *how risk is scored* lives here so it is transparent and tunable
in one place. The design doc (docs/ARCHITECTURE.md) explains the rationale; this
module is the authoritative source the scoring engine actually reads.
"""
from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent          # .../app
ROOT_DIR = BASE_DIR.parent                           # repo root
load_dotenv(ROOT_DIR / ".env")

# --- Paths -----------------------------------------------------------------
# Resolve a relative WRA_DB_PATH against the repo root so the DB location is
# independent of the current working directory (prevents a stray empty DB being
# created elsewhere when the app is launched from another folder).
DB_PATH = Path(os.getenv("WRA_DB_PATH", "weather_risk.db"))
if not DB_PATH.is_absolute():
    DB_PATH = ROOT_DIR / DB_PATH
HUBS_FILE = BASE_DIR / "hubs.json"

# --- LLM -------------------------------------------------------------------
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

# --- Alerts (risk-score-change bonus) --------------------------------------
# If a hub's overall WDRS moves by at least ALERT_THRESHOLD points between two
# scoring runs, an alert fires. With no webhook configured, alerts log to console.
ALERT_WEBHOOK_URL = os.getenv("ALERT_WEBHOOK_URL", "")
ALERT_THRESHOLD = float(os.getenv("ALERT_THRESHOLD", "5.0"))

# --- Historical window -----------------------------------------------------
# Scores are built from the trailing N complete calendar years. "Last year" in a
# user question maps to LAST_FULL_YEAR.
HISTORY_YEARS = 3
LAST_FULL_YEAR = date.today().year - 1
WINDOW_END = date(LAST_FULL_YEAR, 12, 31)
WINDOW_START = date(LAST_FULL_YEAR - HISTORY_YEARS + 1, 1, 1)

# --- Hazard taxonomy -------------------------------------------------------
HAZARDS = ["winter", "flood", "wind", "heat"]

# Overall Weather Disruption Risk Score = weighted sum of hazard sub-scores.
# Weights sum to 1.0.
HAZARD_WEIGHTS = {
    "winter": 0.30,
    "flood": 0.25,
    "wind": 0.25,
    "heat": 0.20,
}

# Each metric is normalized to 0-100 by a linear ramp from `lo` (-> 0) to
# `hi` (-> 100), clamped. Within a hazard, metric sub-scores combine by `weight`
# (weights within a hazard sum to 1.0). Thresholds are judgment-based heuristics
# calibrated to US climate norms, not actuarial values.
SCORING_MODEL = {
    "winter": {
        "snow_days": {"lo": 0, "hi": 60, "weight": 0.40,
                      "label": "snowfall days / yr (>=1cm)"},
        "max_snowfall_cm": {"lo": 0, "hi": 30, "weight": 0.30,
                            "label": "max 1-day snowfall (cm)"},
        "freezing_days": {"lo": 0, "hi": 150, "weight": 0.30,
                          "label": "days at/below freezing / yr"},
    },
    "flood": {
        "heavy_precip_days": {"lo": 0, "hi": 40, "weight": 0.40,
                              "label": "heavy-rain days / yr (>=25mm)"},
        "max_precip_mm": {"lo": 0, "hi": 150, "weight": 0.35,
                          "label": "max 1-day rainfall (mm)"},
        "discharge_ratio": {"lo": 1.0, "hi": 8.0, "weight": 0.25,
                            "label": "river peak/median discharge ratio"},
    },
    "wind": {
        "max_gust_kmh": {"lo": 40, "hi": 130, "weight": 0.40,
                         "label": "max wind gust (km/h)"},
        "high_gust_days": {"lo": 0, "hi": 20, "weight": 0.30,
                           "label": "high-gust days / yr (>=70km/h)"},
        "coastal_exposure": {"lo": 0, "hi": 100, "weight": 0.30,
                             "label": "Gulf/Atlantic hurricane-coast flag (0 or 100)"},
    },
    "heat": {
        "hot_days": {"lo": 0, "hi": 120, "weight": 0.60,
                     "label": "hot days / yr (>=35C)"},
        "max_temp_c": {"lo": 35, "hi": 48, "weight": 0.40,
                       "label": "max temperature (C)"},
    },
}

# Raw-metric detection thresholds (used when counting days from daily series).
THRESHOLDS = {
    "snow_day_cm": 1.0,       # a day "has snowfall" if >= this many cm
    "freezing_c": 0.0,        # tmin <= this counts as a freezing day
    "heavy_precip_mm": 25.0,  # daily precip >= this is a heavy-rain day
    "high_gust_kmh": 70.0,    # daily gust >= this is a high-gust day
    "hot_day_c": 35.0,        # tmax >= this is a hot day
}

# Qualitative risk bands for an overall 0-100 score.
RISK_BANDS = [
    (0, 25, "low"),
    (25, 50, "moderate"),
    (50, 75, "high"),
    (75, 101, "severe"),
]


def load_hubs() -> list[dict]:
    """Return the hub registry as a list of dicts."""
    with open(HUBS_FILE) as f:
        return json.load(f)


def hubs_by_id() -> dict[str, dict]:
    return {h["id"]: h for h in load_hubs()}


def risk_band(score: float) -> str:
    for lo, hi, label in RISK_BANDS:
        if lo <= score < hi:
            return label
    return "severe"
