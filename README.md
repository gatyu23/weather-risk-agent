# Weather Risk Intelligence Agent

An AI agent that helps logistics analysts decide **which US distribution hubs are
most exposed to weather disruption** and should be prioritized for resilience
investment. It ranks and compares hubs, answers factual weather questions, and
explains *why* a hub is risky — conversationally.

The core principle: **a deterministic scoring engine computes every number from
real public weather data; the LLM only picks tools, explains, and formats.** No
risk figure is ever invented by the model.

---

## What it does

Ask things like:
- *"Which hubs in the Midwest are most exposed to winter disruption?"*
- *"Compare Miami and Houston in terms of hurricane and flood exposure."*
- *"What percentage of days in Denver last year had snowfall?"*
- *"Why is the Dallas hub's weather disruption risk high?"*

…and follow up conversationally.

## How requirements are met

| Requirement | Where |
|---|---|
| Deterministic scoring/ranking (not only LLM) | `app/scoring/` — WDRS engine |
| Chat interface | `web/` single-page UI |
| API the chat UI uses | `app/api/main.py` (FastAPI) |
| Structured output (JSON schema) LLM↔code | `app/agent/schemas.py` + Gemini tool declarations & `response_schema` |
| Evaluation set + runner | `eval/eval_set.json`, `eval/run_eval.py` |
| Assumptions / uncertainty / scope | surfaced in the UI, `docs/ARCHITECTURE.md`, and in each answer |
| Bonus: scheduled/webhook alerts | ✅ `app/alerts.py` — [see below](#risk-change-alerts-bonus) |

---

## Quick start

```bash
cd weather-risk-agent
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env            # then edit .env and add your GEMINI_API_KEY
python scripts/seed.py          # fetch weather + compute scores for all hubs
uvicorn app.api.main:app --reload --port 8000
```

Open <http://localhost:8000> and start chatting.

> Get a free Gemini API key at <https://aistudio.google.com/apikey>.
> The deterministic engine, REST endpoints, and `--det` evals work **without** a
> key; only the chat needs one.

## Run the evaluation

```bash
python eval/run_eval.py          # deterministic + agent cases (agent needs key)
python eval/run_eval.py --det    # deterministic only, no key needed
```

---

## Deploy to a public URL (Render)

The repo ships ready to deploy as a public web service via the included
[`render.yaml`](render.yaml) blueprint:

1. Push this folder to a GitHub repo (its root must be this folder, so `app/` sits
   directly inside it).
2. On [render.com](https://render.com): **New + → Blueprint → select the repo**.
   Render reads `render.yaml` and provisions the service.
3. Open the service's **Environment** tab and set `GEMINI_API_KEY` to your key.
   (It is deliberately *not* in the blueprint, so it never enters git.)
4. Wait for the first deploy; the public URL is shown at the top of the service page.
   The web chat is at `/`, the API under `/api/*`.

Notes:
- The pre-seeded `weather_risk.db` is committed, so the deployed agent has scores on
  first boot (Render's free disk is ephemeral). If it ever boots empty, the app
  re-seeds in the background automatically.
- The free tier sleeps after ~15 min idle; the first request after a cold start
  takes a few extra seconds.
- The public `/api/chat` runs Gemini calls on your key with no auth — fine for a
  private demo, but don't share the URL widely.

---

## API

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/chat` | `{message, session_id?}` → agent answer + tool trace |
| GET | `/api/hubs` | list hubs |
| GET | `/api/rankings?region=&hazard=&limit=` | deterministic ranking |
| GET | `/api/hubs/{id}/score` | full WDRS breakdown for a hub |
| POST | `/api/alerts/check` | re-score hubs, return any risk-change alerts |
| GET | `/api/health` | liveness + whether the LLM key is set |

## Risk-change alerts (bonus)

Fires when a hub's overall WDRS moves by at least `ALERT_THRESHOLD` points (default
5) between two scoring runs — e.g. after the data window rolls or weights are retuned.

```bash
python scripts/check_alerts.py           # quiet if nothing moved
python scripts/check_alerts.py --demo     # force one hub over the threshold (demo)
curl -X POST localhost:8000/api/alerts/check   # on-demand via the API
```

Delivery: set `ALERT_WEBHOOK_URL` in `.env` to POST a JSON payload
(Slack/Discord/any receiver); if unset, alerts log to the console. Schedule it with
cron, e.g. every 6 hours:

```cron
0 */6 * * * cd /path/to/weather-risk-agent && .venv/bin/python scripts/check_alerts.py
```

## The scoring model (WDRS)

Each hub gets a **Weather Disruption Risk Score** (0–100) = weighted blend of four
hazard sub-scores, each built from the **last 3 full years** of Open-Meteo history:

| Hazard | Weight | Raw signals |
|---|---|---|
| Winter | 0.30 | snow days/yr, max 1-day snowfall, freezing days/yr |
| Flood | 0.25 | heavy-rain days/yr, max 1-day rainfall, river peak/median discharge ratio |
| Wind (hurricane proxy) | 0.25 | max gust, high-gust days/yr, Gulf/Atlantic hurricane-coast flag |
| Heat | 0.20 | hot days/yr (≥35 °C), max temperature |

Each raw metric is normalized 0–100 by a documented linear threshold ramp. All
weights/thresholds live in one place — [`app/config.py`](app/config.py) — and are
explained in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Assumptions, uncertainty & scope

- **12 representative US hubs** (not a real network); see `app/hubs.json`.
- Weights/thresholds are **transparent heuristics**, not actuarial models.
- **Hurricane** exposure is a coarse proxy: max wind gusts plus a binary
  **Gulf/Atlantic hurricane-coast flag** (Houston, Miami, Newark) — not a
  storm-track/intensity model. Pacific-coast hubs (LA, Seattle) score 0 on it.
- Scores reflect **recent historical climate**, not a forward-looking forecast.
- River-discharge data is unavailable for some arid grid cells; the flood
  sub-score degrades gracefully (neutral) there.

## Project structure

```
app/        config, data fetchers, scoring engine, agent, FastAPI
web/        single-page chat UI
eval/       evaluation set + runner
scripts/    seed.py (warm cache + score all hubs)
docs/       ARCHITECTURE.md, AI_SESSION.md
```

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the full design and
[`docs/AI_SESSION.md`](docs/AI_SESSION.md) for the build session with the AI agent.
