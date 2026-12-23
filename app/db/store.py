"""Thin SQLite access layer: schema init, hub registry, cache, and score history."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from app.config import DB_PATH, load_hubs

SCHEMA_FILE = Path(__file__).resolve().parent / "schema.sql"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    """Create tables (idempotent) and sync the hub registry from hubs.json."""
    with closing(connect()) as conn, conn:
        conn.executescript(SCHEMA_FILE.read_text())
        for h in load_hubs():
            conn.execute(
                """INSERT INTO hubs (id, name, lat, lon, region, coastal)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                     name=excluded.name, lat=excluded.lat, lon=excluded.lon,
                     region=excluded.region, coastal=excluded.coastal""",
                (h["id"], h["name"], h["lat"], h["lon"], h["region"], int(h["coastal"])),
            )


# --- Cache -----------------------------------------------------------------
def cache_get(key: str) -> dict | None:
    with closing(connect()) as conn:
        row = conn.execute(
            "SELECT payload FROM weather_cache WHERE cache_key = ?", (key,)
        ).fetchone()
    return json.loads(row["payload"]) if row else None


def cache_put(key: str, payload: dict) -> None:
    with closing(connect()) as conn, conn:
        conn.execute(
            """INSERT INTO weather_cache (cache_key, payload, fetched_at)
               VALUES (?, ?, ?)
               ON CONFLICT(cache_key) DO UPDATE SET
                 payload=excluded.payload, fetched_at=excluded.fetched_at""",
            (key, json.dumps(payload), _now()),
        )


# --- Scores ----------------------------------------------------------------
def save_score(hub_id: str, overall: float, band: str, detail: dict) -> None:
    with closing(connect()) as conn, conn:
        conn.execute(
            """INSERT INTO scores (hub_id, scored_at, overall, band, detail)
               VALUES (?, ?, ?, ?, ?)""",
            (hub_id, _now(), overall, band, json.dumps(detail)),
        )


def _latest_score_row(conn: sqlite3.Connection, hub_id: str) -> dict | None:
    row = conn.execute(
        """SELECT overall, band, detail, scored_at FROM scores
           WHERE hub_id = ? ORDER BY scored_at DESC LIMIT 1""",
        (hub_id,),
    ).fetchone()
    if not row:
        return None
    return {
        "overall": row["overall"],
        "band": row["band"],
        "scored_at": row["scored_at"],
        **json.loads(row["detail"]),
    }


def latest_score(hub_id: str) -> dict | None:
    with closing(connect()) as conn:
        return _latest_score_row(conn, hub_id)


def all_latest_scores() -> list[dict]:
    """Latest score row per hub, joined with hub metadata (single connection)."""
    out = []
    with closing(connect()) as conn:
        hubs = conn.execute("SELECT * FROM hubs").fetchall()
        for hub in hubs:
            latest = _latest_score_row(conn, hub["id"])
            if latest:
                out.append({**dict(hub), **latest})
    return out
