# Weather Risk Intelligence Agent — Overview

## The assignment
Build an AI agent that helps a logistics company decide **which US distribution
hubs are most exposed to weather disruption** and should be prioritized for
resilience investment. It must rank and compare hubs, answer factual weather
questions, explain its reasoning, and support conversational follow-ups — backed by
**deterministic** scoring (not just LLM output), a chat interface, an API, enforced
JSON-schema I/O between the LLM and the code, and a small evaluation set.

## What I built
A conversational agent over **12 representative US hubs** (Chicago, Minneapolis,
Denver, Dallas, Houston, Miami, Newark, Phoenix, …). You can ask it, in plain
English, questions such as *"Which Midwest hubs are most exposed to winter
disruption?"*, *"Compare Miami and Houston on hurricane and flood exposure,"*
*"What % of days in Denver last year had snowfall?"* and *"Why is Dallas's risk
high?"*, then follow up naturally.

**Core design principle — the LLM never invents numbers.** A deterministic scoring
engine computes every figure from real public weather data; the language model
(Google Gemini) only decides which tool to call, explains results, and formats the
answer. This keeps outputs reproducible, auditable, and grounded.

## How it works
- **Data (public, free, no key):** Open-Meteo Historical Archive (daily snow,
  precipitation, temperature, wind gusts) and Open-Meteo Flood (river discharge),
  over the last 3 full years, cached in SQLite.
- **Scoring — the Weather Disruption Risk Score (WDRS, 0–100):** a weighted blend of
  four hazard sub-scores — **winter, flood, wind (hurricane proxy), and heat** — each
  built from normalized raw metrics. All weights and thresholds live in one config
  file, so the model is transparent and tunable; every score decomposes into its
  contributing metrics, which powers the "why" explanations.
- **Agent:** a Gemini function-calling loop over four tools (`rank_hubs`,
  `compare_hubs`, `get_hub_metric`, `explain_hub_risk`), all backed by the scoring
  engine. The final answer is constrained by a JSON schema and re-validated with
  Pydantic; tool arguments are likewise validated — so **both LLM↔code boundaries are
  strictly typed.**
- **Interface:** a FastAPI backend (`/api/chat` plus read-only ranking endpoints)
  serving a lightweight single-page web chat UI that shows the answer, the exact
  metrics cited, stated assumptions, the tools used, and suggested follow-ups.
- **Storage:** SQLite holds the hub registry, cached weather payloads, and a
  timestamped score history (which also enables the optional alert bonus).

## Meeting the requirements
Deterministic ranking logic ✓ · chat interface ✓ · API the UI consumes ✓ ·
enforced JSON schema between LLM and code ✓ · evaluation set + runner ✓ ·
assumptions/uncertainty surfaced in every answer and in the docs ✓. Validated by an
**offline unit-test suite (17 tests)** covering scoring edge cases plus an
**integration eval (12 cases)** checking both the deterministic engine and the live
agent's tool selection and grounding.

## Scope and honesty
Weights are transparent heuristics, not actuarial models; scores reflect recent
historical climate, not a forecast; and "hurricane exposure" is a coarse binary
Gulf/Atlantic-coast flag, so Pacific-coast hubs score 0 on it. The scheduled/
webhook risk-change **alert bonus is implemented**; voice input is out of scope —
deliberate choices to keep a narrow scope done well.

## Running it
`pip install -r requirements.txt` → add a `GEMINI_API_KEY` to `.env` →
`python scripts/seed.py` → `uvicorn app.api.main:app --port 8000` → open the page.
Full details in `README.md`; design rationale in `docs/ARCHITECTURE.md`; the complete
build session with the AI agent in `docs/AI_SESSION.md`.
