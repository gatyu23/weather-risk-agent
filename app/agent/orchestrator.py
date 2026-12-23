"""Conversation orchestrator: the agentic loop tying Gemini to the tools.

Design: a manual function-calling loop (so every number comes from a tool /
the deterministic engine), followed by one final call constrained by a JSON
`response_schema` so the answer that reaches our code is schema-valid.

Sessions are kept in memory keyed by session_id, enabling conversational
follow-ups within a process.
"""
from __future__ import annotations

import json
from collections import OrderedDict

from google.genai import types

from app.agent import llm, tools
from app.agent.schemas import HAZARD_ENUM, HUB_DIRECTORY, AgentResponse
from app.config import HAZARD_WEIGHTS, HISTORY_YEARS, LAST_FULL_YEAR

MAX_TOOL_STEPS = 6
MAX_SESSIONS = 200      # LRU cap on concurrent sessions kept in memory
MAX_HISTORY_TURNS = 8   # keep only the last N user turns per session

_HUB_LINES = "\n".join(f"  - {name} (id: {hid})"
                       for hid, name in HUB_DIRECTORY.items())

SYSTEM_PROMPT = f"""\
You are the Weather Risk Intelligence Agent for a US logistics company that runs
regional distribution hubs. Analysts ask you which hubs are most exposed to
weather disruption so they can prioritize resilience investment.

HOW RISK IS MEASURED (do not recompute these — always call a tool):
- Each hub has a Weather Disruption Risk Score (WDRS), 0-100, from four hazard
  sub-scores: winter, flood, wind (hurricane proxy), heat. Overall is a weighted
  blend (winter {HAZARD_WEIGHTS['winter']}, flood {HAZARD_WEIGHTS['flood']}, \
wind {HAZARD_WEIGHTS['wind']}, heat {HAZARD_WEIGHTS['heat']}).
- Scores are built from the last {HISTORY_YEARS} full years of Open-Meteo history.
  "Last year" means {LAST_FULL_YEAR}.

KNOWN HUBS (map the user's city names to these ids):
{_HUB_LINES}

TOOLS — pick the one that fits and pass hub ids from the list above:
- rank_hubs: "which hubs are most exposed..." (optionally by region/hazard)
- compare_hubs: "compare X and Y"
- get_hub_metric: a specific factual number (e.g. % of days with snowfall)
- explain_hub_risk: "why is X's risk high" (hazard breakdown + drivers)
- list_hubs: when unsure which hubs exist
Valid hazards: {", ".join(HAZARD_ENUM)}.

RULES:
- Never invent numbers. Every figure must come from a tool result, and every number
  you state in `answer` must also appear in `metrics_cited`.
- SCOPE: you ONLY handle weather-disruption risk for the 12 tracked hubs. If the user
  asks for anything else (stories, trivia, coding, general chat, unrelated topics),
  politely decline in one sentence, say what you CAN help with, and do NOT repeat or
  cite any facts or metrics from earlier turns. Return empty metrics_cited and
  hubs_referenced for such refusals.
- If the user names a city that is NOT one of the 12 hubs, say it isn't covered and
  name the hubs you do track — NEVER substitute a different hub for it.
- If the user's premise is false (e.g. asks why a low-risk hazard is "high"), correct
  it directly from the tool data instead of going along with it.
- Be concise and analyst-like: lead with the answer, then the reasoning.
- State relevant assumptions/uncertainty: weights are heuristics; scores are historical,
  not a forecast; "hurricane exposure" is a binary Gulf/Atlantic-coast flag (a rough
  proxy, NOT an actuarial hurricane score), so Pacific-coast hubs score 0 on it.
"""

_FINAL_INSTRUCTION = (
    "Now write your final answer for the user as JSON matching the required schema. "
    "Base every number on THIS turn's tool results; if no tool was called this turn, "
    "do not cite numbers from earlier turns. Keep `answer` conversational."
)

_RETRY_INSTRUCTION = (
    "Your previous response did not match the required JSON schema. Return ONLY valid "
    "JSON matching the schema exactly, with all required fields."
)

# session_id -> list[types.Content] (LRU: most-recently used last)
_SESSIONS: "OrderedDict[str, list]" = OrderedDict()


def reset_session(session_id: str) -> None:
    _SESSIONS.pop(session_id, None)


def _get_history(session_id: str) -> list:
    """Fetch (or create) a session's history, applying LRU eviction."""
    if session_id in _SESSIONS:
        _SESSIONS.move_to_end(session_id)
    else:
        _SESSIONS[session_id] = []
        while len(_SESSIONS) > MAX_SESSIONS:
            _SESSIONS.popitem(last=False)  # evict least-recently used
    return _SESSIONS[session_id]


def _is_user_message(content) -> bool:
    """True for a user *text* turn (not a function-response content)."""
    parts = content.parts or []
    return (content.role == "user" and parts
            and getattr(parts[0], "text", None)
            and not getattr(parts[0], "function_response", None))


def _truncate_history(history: list) -> None:
    """Drop oldest whole turns beyond MAX_HISTORY_TURNS, cutting only on a user
    message boundary so no function-response / thought_signature part is orphaned."""
    starts = [i for i, c in enumerate(history) if _is_user_message(c)]
    if len(starts) > MAX_HISTORY_TURNS:
        cut = starts[len(starts) - MAX_HISTORY_TURNS]
        del history[:cut]


def _config_with_tools() -> types.GenerateContentConfig:
    return types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        tools=tools.GEMINI_TOOLS,
        temperature=0,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )


def _parse_final(final) -> dict | None:
    """Parse + validate a Phase-2 response into an AgentResponse dict, or None."""
    try:
        return AgentResponse(**json.loads(final.text)).model_dump()
    except Exception:
        return None


def chat(session_id: str, message: str) -> dict:
    """Run one user turn. Returns {response: AgentResponse dict, tool_calls: [...]}."""
    llm.get_client()  # fail fast if the key is missing
    history = _get_history(session_id)
    history.append(types.Content(role="user", parts=[types.Part(text=message)]))

    tool_trace: list[dict] = []

    # --- Phase 1: tool-calling loop -----------------------------------------
    for _ in range(MAX_TOOL_STEPS):
        resp = llm.generate(contents=history, config=_config_with_tools())
        calls = resp.function_calls
        if not calls:
            history.append(resp.candidates[0].content)  # model's text turn
            break
        history.append(resp.candidates[0].content)       # model's tool-call turn
        parts = []
        for fc in calls:
            args = dict(fc.args) if fc.args else {}
            result = tools.dispatch(fc.name, args)
            tool_trace.append({"tool": fc.name, "args": args, "result": result})
            parts.append(
                types.Part.from_function_response(name=fc.name,
                                                  response={"result": result})
            )
        history.append(types.Content(role="user", parts=parts))

    # --- Phase 2: enforce structured final answer (schema-constrained) -------
    structured_config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        response_mime_type="application/json",
        response_schema=AgentResponse,
        temperature=0,
    )
    final = llm.generate(
        contents=history + [
            types.Content(role="user", parts=[types.Part(text=_FINAL_INSTRUCTION)])
        ],
        config=structured_config,
    )
    payload = _parse_final(final)

    # One bounded re-ask if validation failed, then a safe raw-text fallback.
    if payload is None:
        final = llm.generate(
            contents=history + [
                types.Content(role="user", parts=[types.Part(text=_FINAL_INSTRUCTION)]),
                types.Content(role="model",
                              parts=[types.Part(text=final.text or "")]),
                types.Content(role="user", parts=[types.Part(text=_RETRY_INSTRUCTION)]),
            ],
            config=structured_config,
        )
        payload = _parse_final(final)

    if payload is None:
        payload = {
            "answer": (final.text or "I couldn't format a structured answer."),
            "hubs_referenced": [], "metrics_cited": [],
            "assumptions": ["Structured output validation failed; raw text shown."],
            "follow_ups": [],
        }

    # Persist a compact model turn for continuity, then bound the stored history.
    history.append(types.Content(role="model",
                                 parts=[types.Part(text=payload["answer"])]))
    _truncate_history(history)
    return {"response": payload, "tool_calls": tool_trace}
