"""Period-specific factual metric lookups (e.g. '% of days last year with snow').

Separate from the scoring engine because these answer direct factual questions
over an arbitrary period, not the fixed scoring window. Still fully deterministic.
"""
from __future__ import annotations

from datetime import date

from app.config import LAST_FULL_YEAR, THRESHOLDS, WINDOW_END, WINDOW_START
from app.data import open_meteo
from app.scoring.kpi import _clean

# metric -> (archive daily key, comparator, threshold, unit, human label)
_COUNT_METRICS = {
    "snowfall_days": ("snowfall_sum", "ge", THRESHOLDS["snow_day_cm"], "cm",
                      "days with snowfall"),
    "rain_days": ("precipitation_sum", "ge", 1.0, "mm", "days with measurable rain"),
    "heavy_rain_days": ("precipitation_sum", "ge", THRESHOLDS["heavy_precip_mm"],
                        "mm", "days with heavy rain (>=25mm)"),
    "freezing_days": ("temperature_2m_min", "le", THRESHOLDS["freezing_c"], "C",
                      "days at/below freezing"),
    "hot_days": ("temperature_2m_max", "ge", THRESHOLDS["hot_day_c"], "C",
                 "days at/above 35C"),
}
_MAX_METRICS = {
    "max_snowfall_cm": ("snowfall_sum", "cm", "max 1-day snowfall"),
    "max_precip_mm": ("precipitation_sum", "mm", "max 1-day rainfall"),
    "max_temp_c": ("temperature_2m_max", "C", "max temperature"),
    "max_gust_kmh": ("wind_gusts_10m_max", "km/h", "max wind gust"),
}

SUPPORTED_METRICS = sorted(set(_COUNT_METRICS) | set(_MAX_METRICS))


def resolve_period(period: str) -> tuple[date, date, str]:
    if period == "last_year":
        return date(LAST_FULL_YEAR, 1, 1), date(LAST_FULL_YEAR, 12, 31), \
            f"{LAST_FULL_YEAR}"
    # default: full scoring window
    return WINDOW_START, WINDOW_END, \
        f"{WINDOW_START.year}-{WINDOW_END.year}"


def period_metric(hub: dict, metric: str, period: str = "last_year") -> dict:
    start, end, label = resolve_period(period)
    archive = open_meteo.fetch_archive(hub, start, end)
    result = {
        "hub": hub["name"],
        "metric": metric,
        "period": label,
    }

    if metric in _COUNT_METRICS:
        key, cmp_, thr, unit, human = _COUNT_METRICS[metric]
        series = _clean(archive.get(key, []))
        total = len(series)
        count = sum(1 for v in series if (v >= thr if cmp_ == "ge" else v <= thr))
        pct = round(count / total * 100, 1) if total else 0.0
        result.update({
            "count": count,
            "total_days": total,
            "percent_of_days": pct,
            "description": human,
            "summary": f"{hub['name']} had {count} {human} in {label} "
                       f"({pct}% of {total} days).",
        })
    elif metric in _MAX_METRICS:
        key, unit, human = _MAX_METRICS[metric]
        series = _clean(archive.get(key, []))
        value = round(max(series), 1) if series else 0.0
        result.update({
            "value": value,
            "unit": unit,
            "description": human,
            "summary": f"{hub['name']} {human} in {label} was {value} {unit}.",
        })
    else:
        result.update({
            "error": f"Unsupported metric '{metric}'.",
            "supported_metrics": SUPPORTED_METRICS,
        })
    return result
