-- Weather Risk Intelligence Agent — SQLite schema
-- Embedded, zero-config storage: hub registry, cached API payloads, score history.

CREATE TABLE IF NOT EXISTS hubs (
    id       TEXT PRIMARY KEY,
    name     TEXT NOT NULL,
    lat      REAL NOT NULL,
    lon      REAL NOT NULL,
    region   TEXT NOT NULL,
    coastal  INTEGER NOT NULL DEFAULT 0
);

-- Raw API responses, keyed so repeat/offline demo runs are fast & deterministic.
CREATE TABLE IF NOT EXISTS weather_cache (
    cache_key   TEXT PRIMARY KEY,   -- e.g. "archive:denver:2023-01-01:2025-12-31"
    payload     TEXT NOT NULL,      -- JSON blob
    fetched_at  TEXT NOT NULL       -- ISO timestamp
);

-- One row per hub per scoring run. The timestamp enables score-history diffs,
-- which a future alert bonus would use to detect risk-score changes.
CREATE TABLE IF NOT EXISTS scores (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    hub_id      TEXT NOT NULL,
    scored_at   TEXT NOT NULL,      -- ISO timestamp
    overall     REAL NOT NULL,
    band        TEXT NOT NULL,
    detail      TEXT NOT NULL,      -- full JSON: sub-scores + raw metrics
    FOREIGN KEY (hub_id) REFERENCES hubs (id)
);

CREATE INDEX IF NOT EXISTS idx_scores_hub_time ON scores (hub_id, scored_at DESC);
