# Weather Risk Intelligence Agent — Overview

**Live deployment:** https://weather-risk-agent-zgj6.onrender.com
**Source:** https://github.com/gatyu23/weather-risk-agent

## The problem
A US logistics company must decide which of its distribution hubs to prioritize for
weather-resilience investment. This agent supports that decision: it ranks and
compares hubs by weather-disruption exposure, answers factual questions about
historical weather, and explains its reasoning in a natural back-and-forth
conversation.

## What I built
A conversational agent covering the 12 distribution hubs defined in `app/hubs.json`.
A user can ask, for example, "Rank all hubs by overall disruption risk," "Compare
Denver and Miami on winter exposure," or "What share of days in Denver last year had
snowfall?" — and receive grounded, explained answers that support follow-up
questions.

## Core design principle
The LLM never invents numbers. A deterministic scoring engine computes every figure
from real public weather data; the language model only selects which tool to call,
interprets the results, and formats the explanation. This keeps the quantitative
output reproducible and auditable while preserving a natural conversational surface.

## How it works
- **Data:** Open-Meteo Archive and Flood APIs (free, no key), over the last three
  full calendar years, cached in SQLite.
- **Scoring:** The Weather Disruption Risk Score (WDRS, 0–100) is a weighted blend of
  winter, flood, wind (a hurricane proxy), and heat sub-scores, each built from
  normalized weather metrics. All weights and thresholds live in `app/config.py`, and
  every score decomposes into the metrics that produced it.
- **Agent:** An AI agent (Google Gemini) interprets each question, decides which
  tools to call to pull the relevant numbers from the deterministic engine, and
  explains the result in plain language — handling natural follow-ups along the way.
  Its output is kept structured and grounded, so the model orchestrates and explains
  but never invents a figure.
- **Interface & API:** A FastAPI service (`app/api/main.py`) serves a single-page chat
  UI from `web/` and exposes the same capabilities as JSON endpoints.
- **Storage:** SQLite holds the hub registry, the weather cache, and a timestamped
  score history.

## Requirements met
Deterministic ranking ✓ · conversational chat UI ✓ · HTTP API ✓ · enforced JSON
schema ✓ · evaluation set + runner ✓ · explicit assumptions/uncertainty ✓ ·
scheduled/webhook risk-change alert bonus ✓.
Validated by an offline unit-test suite (24 tests) and an integration eval (12 cases)
covering both the deterministic engine and the agent's tool selection and grounding.

## Assumptions & scope
The scoring weights are transparent heuristics calibrated to US climate norms, not
actuarial values. Scores are historical, not a forecast. Hurricane exposure is a
binary Gulf/Atlantic-coast flag, so Pacific-coast hubs score zero on that dimension.
A voice interface was left out deliberately to keep the scope narrow and the core
done well.
