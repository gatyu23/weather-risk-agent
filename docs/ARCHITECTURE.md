# Architecture & Design

Weather Risk Intelligence Agent — design document.

## 1. System architecture

```
                 ┌─────────────────────────────┐
                 │  Browser — web chat UI       │
                 │  (web/: HTML/CSS/vanilla JS) │
                 └───────────────┬─────────────┘
                                 │  POST /api/chat {message, session_id}
                                 ▼
                 ┌─────────────────────────────┐
                 │  FastAPI  (app/api/main.py)  │
                 │  REST + serves the UI        │
                 └───────────────┬─────────────┘
                                 │
                                 ▼
          ┌──────────────────────────────────────────────┐
          │  Orchestrator (app/agent/orchestrator.py)     │
          │  manual function-calling loop with Gemini     │
          └───────┬───────────────────────────┬──────────┘
                  │ tool calls (typed args)    │ final answer
                  ▼                            │  (JSON response_schema)
          ┌───────────────┐                   ▼
          │ Tools         │            validated by Pydantic
          │ (agent/tools) │            → returned to UI
          └──────┬────────┘
                 │ calls
                 ▼
          ┌──────────────────────────────┐
          │ Service (scoring/service.py)  │  rank / compare / explain / metric
          └──────┬───────────────────────┘
                 ▼
          ┌──────────────────────────────┐      ┌───────────────────────┐
          │ Scoring engine (scoring/)     │◄────►│ SQLite + JSON cache    │
          │ deterministic WDRS            │      │ (db/: hubs, cache,     │
          └──────┬───────────────────────┘      │  scores history)       │
                 │ fetch (cache-first)           └───────────────────────┘
                 ▼
          ┌──────────────────────────────┐
          │ Data layer (data/)            │  Open-Meteo archive + flood
          │                               │  (free, no API key)
          └──────────────────────────────┘
```

### Components and how they talk

- **Web UI** (`web/`) — a dependency-free single page. Sends the user's message
  and a `session_id` to `POST /api/chat`, renders the answer plus cited metrics,
  assumptions, the tool trace, and clickable follow-ups.
- **API** (`app/api/main.py`) — FastAPI. Hosts the agent endpoint and read-only
  deterministic endpoints (`/api/rankings`, `/api/hubs/{id}/score`), and serves
  the static UI. Deterministic endpoints let you inspect the engine without the LLM.
- **Orchestrator** (`app/agent/orchestrator.py`) — runs a **manual function-calling
  loop**: Gemini chooses a tool, we execute it against the engine, feed the real
  result back, and repeat until the model is done. Then a **second, constrained
  call** forces the final answer to match a JSON schema.
- **Tools** (`app/agent/tools.py`) — Gemini `FunctionDeclaration`s with
  enum-constrained arguments, plus a dispatcher that calls the service.
- **Service** (`app/scoring/service.py`) — one shared backend for tools, the API,
  and the eval runner: `rank_hubs`, `compare_hubs`, `explain_hub`, `get_metric`.
- **Scoring engine** (`app/scoring/`) — the deterministic heart (see §3).
- **Data layer** (`app/data/`) — Open-Meteo historical archive + river flood,
  both free and key-less, cached in SQLite.

### Request flow (one question)

1. UI → `POST /api/chat`.
2. Orchestrator loads session history, calls Gemini with the system prompt and tool
   declarations.
3. Gemini emits a typed function call → dispatcher → service → engine (cache-first;
   fetch + compute + store on a miss) → real numbers returned to Gemini.
4. When Gemini stops calling tools, a final call with `response_schema` returns a
   JSON object, re-validated with Pydantic.
5. API returns `{answer, hubs_referenced, metrics_cited, assumptions, follow_ups}`
   plus the tool trace; UI renders it.

## 2. Repository structure

```
weather-risk-agent/
  README.md
  requirements.txt
  .env.example
  app/
    config.py            # paths, LLM settings, SCORING MODEL (weights/thresholds)
    hubs.json            # 12 US hubs: id, name, lat/lon, region, coastal + hurricane_coast flags
    data/
      open_meteo.py      # archive + flood fetchers (cache-first, retries)
    scoring/
      kpi.py             # raw-metric extraction from daily series
      engine.py          # normalization + WDRS computation
      query.py           # period-specific factual lookups (e.g. snow-day %)
      service.py         # rank / compare / explain / metric (shared backend)
    agent/
      schemas.py         # enum vocabularies + Pydantic tool-arg & response schemas
      tools.py           # Gemini function declarations + validated dispatch
      llm.py             # Gemini client (lazy singleton) + retry wrapper
      orchestrator.py    # function-calling loop + structured final answer
    api/
      main.py            # FastAPI app + static UI mount
    db/
      schema.sql         # hubs, weather_cache, scores
      store.py           # SQLite access
  web/                   # index.html, style.css, app.js
  tests/                 # test_engine.py (hermetic unit tests, offline)
  eval/                  # eval_set.json, run_eval.py (integration suite)
  scripts/               # seed.py
  docs/                  # ARCHITECTURE.md, AI_SESSION.md
```

## 3. Deterministic scoring model (WDRS)

**Weather Disruption Risk Score**, 0–100 per hub, is a weighted blend of four
hazard sub-scores. Every number the agent reports originates here.

```
WDRS = 0.30·winter + 0.25·flood + 0.25·wind + 0.20·heat
```

Each hazard sub-score is a weighted blend of normalized raw metrics. A raw metric
`x` is normalized to 0–100 by a linear ramp with documented bounds `[lo, hi]`:

```
norm(x) = clamp( (x − lo) / (hi − lo) · 100, 0, 100 )
```

| Hazard | Metric (raw) | lo → hi | Metric weight |
|---|---|---|---|
| Winter | snow days/yr (≥1 cm) | 0 → 60 | 0.40 |
| | max 1-day snowfall (cm) | 0 → 30 | 0.30 |
| | freezing days/yr (≤0 °C) | 0 → 150 | 0.30 |
| Flood | heavy-rain days/yr (≥25 mm) | 0 → 40 | 0.40 |
| | max 1-day rainfall (mm) | 0 → 150 | 0.35 |
| | river peak/median discharge ratio | 1 → 8 | 0.25 |
| Wind | max wind gust (km/h) | 40 → 130 | 0.40 |
| | high-gust days/yr (≥70 km/h) | 0 → 20 | 0.30 |
| | Gulf/Atlantic hurricane-coast flag (0 or 100) | 0 → 100 | 0.30 |
| Heat | hot days/yr (≥35 °C) | 0 → 120 | 0.60 |
| | max temperature (°C) | 35 → 48 | 0.40 |

**Why these choices**
- **Annualized counts** (days/yr) make hubs comparable regardless of window length.
- **River peak/median discharge ratio** is a *size-independent* flashiness proxy —
  absolute discharge is meaningless across rivers of different sizes.
- **Hurricane-coast flag** is a deliberately simple, *honest* proxy: a binary
  `hurricane_coast` flag set only for Gulf/Atlantic hubs (Houston, Miami, Newark),
  worth a fixed 100 on that one metric. It is **not** an actuarial hurricane score.
  Pacific-coast hubs (LA, Seattle) are `coastal` but score 0 here, since they face
  essentially no hurricane risk — the `coastal` flag is kept only for display. A full
  storm-track/intensity model is out of scope; gusts + this flag capture the signal.
- Weights express judgment (winter and the blend of flood/wind dominate logistics
  disruption in the US); they are **transparent and tunable in one file**
  (`app/config.py`) so an analyst can recalibrate without touching logic.

The engine is a **pure function of (metrics, config)** → reproducible, and every
score decomposes into ranked metric contributions, which powers the "why" answers.

## 4. Structured output (JSON schema) — enforced on both LLM↔code boundaries

1. **Tool arguments (LLM → code).** Gemini `FunctionDeclaration`s type and
   enum-constrain every argument, *and* `dispatch` re-validates each call through a
   per-tool Pydantic model (`TOOL_ARG_MODELS` in `schemas.py`, built from the same
   dynamic enums) before touching the service — a bad argument returns a clean error
   dict, never a crash. This is symmetric with the final-answer validation.
2. **Final answer (code ← LLM).** A second Gemini call uses
   `response_mime_type=application/json` with a Pydantic `response_schema`
   (`AgentResponse`: `answer`, `hubs_referenced`, `metrics_cited`, `assumptions`,
   `follow_ups`). The reply is re-validated with Pydantic server-side. On a
   validation failure there is **one bounded re-ask** ("your previous output failed
   the schema; return valid JSON"), then a safe raw-text fallback.

Splitting tool-use from the final structured call keeps each Gemini request simple
and avoids mixing free tool-calling with forced-JSON output in a single turn.

## 5. Data storage choice

**SQLite** (embedded, zero-config, single file) — chosen for a one-day, demo-first
project with no external infrastructure:

- `hubs` — the registry, synced from `hubs.json` on startup.
- `weather_cache` — raw API payloads keyed by `endpoint:hub:start:end`, so repeat
  and **offline** demo runs are fast and deterministic (no re-fetching).
- `scores` — one row per hub per scoring run, **timestamped**. The timestamp is the
  hook for the alert bonus (below) and gives a free score-history audit trail.

For a production multi-node deployment this would become Postgres (plus a job
queue for scheduled scoring), but nothing in the code assumes SQLite specifics.

## 6. Risk-score-change alerts (bonus — built)

`app/alerts.py` re-scores all hubs, snapshots each hub's previously stored `overall`
(from the timestamped `scores` table), and fires when a hub moves by at least
`ALERT_THRESHOLD` points (default 5.0). The core diff (`diff_scores`) is a pure
function, so it is unit-tested offline (`tests/test_alerts.py`).

- **Trigger:** on demand via `POST /api/alerts/check`, or the CLI
  `scripts/check_alerts.py` (for cron — e.g. `0 */6 * * *`). `--demo` perturbs one
  hub's baseline to force an alert for a live demo.
- **Delivery:** POSTs a generic JSON payload to `ALERT_WEBHOOK_URL`
  (Slack/Discord/any receiver); with no URL set, alerts log to the console. Delivery
  failures are caught and logged — the check never raises.
- No schema change was needed — the timestamped `scores` table was the hook.

## 7. Known limitations & intentional trade-offs

- **Historical heuristic, not a forecast.** WDRS summarizes the last **3 full years**
  of climate; it is a transparent heuristic, not a forward-looking or actuarial model.
- **Score compression toward "moderate".** Overall scores cluster mid-range because
  most hubs are severe in only one or two hazards — correct by design; the *hazard
  sub-scores* carry the differentiation and are what the agent surfaces.
- **Hurricane modeling is approximate** — a binary Gulf/Atlantic coast flag (see §3).
- **Heuristic weights** are not validated against historical disruption/outage data.
- **Sessions are in-memory** (per process), LRU-capped (`MAX_SESSIONS`) with history
  truncated to the last `MAX_HISTORY_TURNS` turns. Concurrent requests on the *same*
  `session_id` assume a single user — fine for the demo, not horizontally scaled.
- **Phase-2 extra LLM call.** Enforcing the response schema costs one extra Gemini
  call per turn (tool loop → structured call). Accepted as the price of reliable,
  code-verifiable JSON rather than prompt-and-hope.
- **Raw `Tool trace` in the UI.** The collapsible trace shows raw tool names/args for
  demo and eval transparency; a production UI would map these to human-readable labels.
- 12 fixed hubs; adding one is a line in `hubs.json` + a re-seed.
