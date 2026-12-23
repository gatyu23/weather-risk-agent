# AI Session Log

This project was built in a single working session with an AI coding agent
(**Claude / Claude Code**). This document captures the plan and the course of that
collaboration, as required by the assignment.

---

## 1. Understanding the assignment

The agent began by reading `ASSIGNMENT.pdf` and restating the task: an AI agent for
a logistics company that ranks/compares US distribution hubs by weather-disruption
exposure, explains its reasoning, and supports conversational follow-ups — backed
by **deterministic** scoring (not just LLM output), a chat UI, an API, enforced
JSON schema I/O, and a small eval set.

It flagged two things up front:
- The **full AI session is itself a mandatory deliverable** (this file).
- Provider was open; it recommended Claude but asked the human to choose.

## 2. Decisions (asked before building)

The agent asked four scoping questions. The human's answers:

| Question | Decision |
|---|---|
| LLM provider | **Google Gemini API** (`google-genai`, `gemini-2.5-flash`) |
| Chat interface | **Web chat UI** served by the API |
| Scope | **Core requirements done well** (alert bonus designed-for; voice out) |
| Data storage | **SQLite** (registry, weather cache, score history) |

The human explicitly overrode the agent's default (Claude) in favor of Gemini.

## 3. The plan

A deterministic **Weather Disruption Risk Score (WDRS)** engine computes all
numbers from public weather APIs; the LLM only selects tools, explains, and
formats — so no risk figure is ever hallucinated.

- **Data:** Open-Meteo Archive (historical daily snow/precip/temp/wind) + Open-Meteo
  Flood (river discharge). Both free, no API key.
- **Scoring:** four hazard sub-scores (winter, flood, wind/hurricane, heat),
  normalized by documented thresholds and blended by documented weights, all in one
  config file.
- **Agent:** Gemini manual function-calling loop over four tools (`rank_hubs`,
  `compare_hubs`, `get_hub_metric`, `explain_hub_risk`), with a final JSON-schema-
  constrained answer.
- **Surface:** FastAPI (`/api/chat` + deterministic endpoints) serving a vanilla-JS
  chat UI.
- **Storage:** SQLite — hubs, weather cache, timestamped score history.
- **Eval:** deterministic engine checks (always run) + agent tool-selection checks
  (run with a key).

Build order: scaffold → data layer → scoring → agent → API/UI → eval → docs.
*(Full approved plan retained in the planning tool; summarized above.)*

## 4. Build narrative

The agent built bottom-up so each layer was verified before the next depended on it.

1. **Scaffold** — repo tree, `requirements.txt`, `.env.example`, `hubs.json` (12
   hubs spanning Midwest, South, coastal, mountain, desert), SQLite schema.
2. **Data + scoring** — fetchers, `kpi.py` (raw-metric extraction), `engine.py`
   (normalization + WDRS). Ran `scripts/seed.py` against the **live** Open-Meteo API.
3. **Agent** — before writing the loop, the agent **inspected the installed
   `google-genai` source** to confirm the exact function-calling conventions
   (function responses wrapped in a `role="user"` content with
   `response={"result": …}`), rather than guessing. Then wrote schemas, tools, the
   client wrapper, and the orchestrator.
4. **API + UI** — FastAPI and the single-page chat; verified the deterministic
   endpoints over HTTP.
5. **Eval + docs** — pulled ground-truth values from the engine first, wrote the
   eval set to match, then these docs.

## 5. Issues encountered & fixes

- **Transient SSL/connect timeout** from Open-Meteo mid-seed (Denver). Fix: added
  **exponential-backoff retries** to the HTTP getter (`app/data/open_meteo.py`).
  Re-ran; all 12 hubs scored. (A slow flood-API call for Seattle later just needed
  time — the retry/caching handled it, and results are now cached.)
- **Mixing tools with forced JSON** in one Gemini call is brittle. Fix: a two-phase
  design — tool-calling loop first, then a separate `response_schema`-constrained
  call for the final answer.
- **Score compression** — overall scores cluster in "moderate" because most hubs are
  severe in only one or two hazards. Judged *correct and defensible*: a hub extreme
  in winter but mild otherwise is genuinely moderate overall, and the **hazard
  sub-scores** (where differentiation lives) are sharp and are what the agent
  surfaces. Documented as an assumption rather than artificially inflated.
- **SDK too old for the chosen model.** First live agent run failed with
  `400 … missing thought_signature`. Root cause: the human's key uses a Gemini 3
  "thinking" model (`gemini-3.5-flash-lite`), which requires thought-signature
  round-tripping on function calls that the initially pinned `google-genai==0.8.0`
  couldn't do. Fix: upgraded to `google-genai==3.12.0`; all agent cases then passed.
- **Transient `503 high demand`** from Gemini broke a follow-up turn. Fix: added
  exponential-backoff retries around Gemini calls (`app/agent/llm.py`), mirroring the
  weather-API retries.

## 6. Verification performed

- `scripts/seed.py` scored all 12 hubs from live data and stored them in SQLite.
- Sub-scores sanity-checked and match intuition:
  Denver leads **winter** (65.5), Phoenix **heat** (97.2), Houston **wind** (71.1)
  and **flood** (66.6), Miami has ~0 winter.
- Deterministic endpoints verified over HTTP (e.g. Midwest-by-winter →
  Minneapolis > Kansas City > Chicago).
- **Eval: 12/12 pass** — 8 deterministic engine checks **and** 4 live agent checks
  (correct tool selection + grounded hubs) against the real Gemini API.
- **Live multi-turn chat verified**: the agent resolves follow-up pronouns
  ("why is *that top one* so exposed?" → Minneapolis; "how does *it* compare to
  Denver?" → compares Minneapolis vs Denver) and every number it states matches the
  engine (e.g. Minneapolis 141.7 freezing days/yr; Denver winter 65.5 vs
  Minneapolis 54.4).

## 7. Open / deferred (honest scoping)

- **Voice** input/output: out of scope.
- **Deployment to a public URL**: runs locally; deployment deferred.
- (The **alert bonus** was initially deferred, then built — see §8.)

## 8. Review & hardening pass

A full read-only engineering review followed, then a focused fix pass:

- **Honest hurricane proxy.** Replaced the broad `coastal` flag with a
  `hurricane_coast` flag (Gulf/Atlantic only) feeding `coastal_exposure`. This
  dropped the wind/hurricane sub-score of the two Pacific hubs by 30 each
  (LA 46.3→16.3, Seattle 61.1→31.1); all Gulf/Atlantic and inland hubs unchanged.
- **Removed dead code / fixed docs.** Deleted the never-called `nws.py` and unused
  `CACHE_DIR`; corrected README/ARCHITECTURE/this file to describe Open-Meteo-only
  data and SQLite-only caching.
- **Fixed an out-of-scope bug.** In a multi-turn session, "tell me a story" after a
  valid query used to *recycle* the prior turn's metrics. Root cause was prompt-level
  (no explicit scope-refusal rule + a Phase-2 instruction that reached back to earlier
  tool results). Fixed with a scope-refusal rule, a no-substitution rule, a
  false-premise-correction rule, a prose⊆`metrics_cited` rule, and a Phase-2
  instruction that only cites *this* turn's tools.
- **Symmetric validation + bounded retry.** Added per-tool Pydantic arg models
  (strict LLM→tool boundary) and one bounded re-ask on final-answer schema failure.
- **Hygiene.** LRU-capped sessions + history truncation; `contextlib.closing` on all
  SQLite connections; 2000-char input limits (API + UI).
- **Hermetic tests.** Added `tests/test_engine.py` (17 offline unit tests: engine/kpi
  edge cases, leap-year percentage, tool-arg validation, history truncation).

## 9. Alert bonus (built)

Implemented the scheduled/webhook risk-change alert (`app/alerts.py`): re-score all
hubs, diff each hub's new overall WDRS against its previously stored score, and fire
when the move ≥ `ALERT_THRESHOLD`. Delivery is a generic JSON webhook
(`ALERT_WEBHOOK_URL`) with a console fallback; triggered on demand via
`POST /api/alerts/check` or `scripts/check_alerts.py` (cron-friendly, `--demo` to
force an alert). The pure diff is covered by 7 offline tests. Verified end-to-end:
quiet on unchanged data, a +20 Denver alert under `--demo`, and a successful webhook
POST to a throwaway receiver.

## 9. How to run

See [`../README.md`](../README.md). In short: create a venv, install, add
`GEMINI_API_KEY` to `.env`, `python scripts/seed.py`, then
`uvicorn app.api.main:app --port 8000` and open the page. Tests: `pytest tests/`.
