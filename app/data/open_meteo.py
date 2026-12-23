"""Open-Meteo fetchers (free, no API key).

- Archive API: historical daily weather (snow, precip, temp, wind gusts).
- Flood API:   daily river discharge for the flood sub-score.

All responses are cached in SQLite (via db.store) so repeat and offline demo runs
are fast and deterministic.
"""
from __future__ import annotations

import time
from datetime import date

import httpx

from app.db import store

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
FLOOD_URL = "https://flood-api.open-meteo.com/v1/flood"

ARCHIVE_DAILY = [
    "snowfall_sum",
    "precipitation_sum",
    "temperature_2m_max",
    "temperature_2m_min",
    "wind_gusts_10m_max",
]

_TIMEOUT = httpx.Timeout(30.0)


def _get(url: str, params: dict, retries: int = 3) -> dict:
    """GET with small exponential backoff for transient network/5xx errors."""
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            with httpx.Client(timeout=_TIMEOUT) as client:
                resp = client.get(url, params=params)
                resp.raise_for_status()
                return resp.json()
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            last_exc = exc
            if attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
    raise last_exc  # type: ignore[misc]


def fetch_archive(hub: dict, start: date, end: date) -> dict:
    """Return the `daily` block of the Open-Meteo archive response for a hub."""
    key = f"archive:{hub['id']}:{start.isoformat()}:{end.isoformat()}"
    cached = store.cache_get(key)
    if cached is not None:
        return cached

    data = _get(
        ARCHIVE_URL,
        {
            "latitude": hub["lat"],
            "longitude": hub["lon"],
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "daily": ",".join(ARCHIVE_DAILY),
            "timezone": "auto",
        },
    )
    daily = data.get("daily", {})
    store.cache_put(key, daily)
    return daily


def fetch_flood(hub: dict, start: date, end: date) -> dict:
    """Return the `daily` river-discharge block for a hub. Returns {} if the
    flood model has no data for the location (e.g. arid/no-river grid cells)."""
    key = f"flood:{hub['id']}:{start.isoformat()}:{end.isoformat()}"
    cached = store.cache_get(key)
    if cached is not None:
        return cached

    try:
        data = _get(
            FLOOD_URL,
            {
                "latitude": hub["lat"],
                "longitude": hub["lon"],
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "daily": "river_discharge",
            },
        )
        daily = data.get("daily", {})
    except httpx.HTTPError:
        daily = {}
    store.cache_put(key, daily)
    return daily
