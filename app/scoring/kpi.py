"""Raw-metric extraction from daily weather series.

Pure functions: given Open-Meteo daily arrays, compute the raw physical metrics
(e.g. snowfall days/yr, max 1-day rainfall) that the scoring engine normalizes.
No LLM, no I/O — fully deterministic and unit-testable.
"""
from __future__ import annotations

from statistics import median

from app.config import THRESHOLDS


def _clean(values: list) -> list[float]:
    return [v for v in (values or []) if v is not None]


def count_at_least(values: list, threshold: float) -> int:
    return sum(1 for v in _clean(values) if v >= threshold)


def count_at_most(values: list, threshold: float) -> int:
    return sum(1 for v in _clean(values) if v <= threshold)


def safe_max(values: list) -> float:
    cleaned = _clean(values)
    return max(cleaned) if cleaned else 0.0


def discharge_ratio(values: list) -> float:
    """Peak / median river discharge — a size-independent 'flashiness' proxy.
    Returns 1.0 (neutral) when there is no usable flood data."""
    cleaned = [v for v in _clean(values) if v > 0]
    if len(cleaned) < 2:
        return 1.0
    med = median(cleaned)
    return max(cleaned) / med if med > 0 else 1.0


def extract_metrics(hub: dict, archive: dict, flood: dict, years: int) -> dict:
    """Compute annualized raw metrics for a hub over the scoring window.

    'days / yr' metrics divide total qualifying days by the number of full years
    in the window so hubs are comparable regardless of window length.
    """
    years = max(years, 1)
    snow = archive.get("snowfall_sum", [])
    precip = archive.get("precipitation_sum", [])
    tmax = archive.get("temperature_2m_max", [])
    tmin = archive.get("temperature_2m_min", [])
    gust = archive.get("wind_gusts_10m_max", [])
    discharge = flood.get("river_discharge", [])

    return {
        # winter
        "snow_days": round(count_at_least(snow, THRESHOLDS["snow_day_cm"]) / years, 1),
        "max_snowfall_cm": round(safe_max(snow), 1),
        "freezing_days": round(count_at_most(tmin, THRESHOLDS["freezing_c"]) / years, 1),
        # flood
        "heavy_precip_days": round(
            count_at_least(precip, THRESHOLDS["heavy_precip_mm"]) / years, 1),
        "max_precip_mm": round(safe_max(precip), 1),
        "discharge_ratio": round(discharge_ratio(discharge), 2),
        # wind / hurricane
        "max_gust_kmh": round(safe_max(gust), 1),
        "high_gust_days": round(
            count_at_least(gust, THRESHOLDS["high_gust_kmh"]) / years, 1),
        "coastal_exposure": 100.0 if hub.get("hurricane_coast") else 0.0,
        # heat
        "hot_days": round(count_at_least(tmax, THRESHOLDS["hot_day_c"]) / years, 1),
        "max_temp_c": round(safe_max(tmax), 1),
    }
