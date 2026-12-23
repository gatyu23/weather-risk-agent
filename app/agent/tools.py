"""Agent tools: Gemini function declarations + dispatch to the deterministic
service. Every tool returns real, engine-computed numbers — the LLM never
fabricates data, it only decides which tool to call and how to explain results.
"""
from __future__ import annotations

from google.genai import types
from pydantic import ValidationError

from app.agent.schemas import (
    HAZARD_ENUM,
    HUB_IDS,
    METRIC_ENUM,
    PERIOD_ENUM,
    REGIONS,
    TOOL_ARG_MODELS,
)
from app.scoring import service


def _schema(**props):
    return types.Schema(type=types.Type.OBJECT, **props)


# --- Function declarations (the contract Gemini sees) ----------------------
TOOL_DECLARATIONS = [
    types.FunctionDeclaration(
        name="rank_hubs",
        description=("Rank distribution hubs by weather disruption risk. Optionally "
                     "filter by region and/or rank by a specific hazard instead of "
                     "overall risk. Use for 'which hubs are most exposed...' questions."),
        parameters=_schema(
            properties={
                "region": types.Schema(type=types.Type.STRING, enum=REGIONS,
                    description="Optional region filter (e.g. 'Midwest')."),
                "hazard": types.Schema(type=types.Type.STRING, enum=HAZARD_ENUM,
                    description="Optional: rank by this hazard instead of overall."),
                "limit": types.Schema(type=types.Type.INTEGER,
                    description="Optional max number of hubs to return."),
            },
        ),
    ),
    types.FunctionDeclaration(
        name="compare_hubs",
        description=("Compare two hubs side by side on overall risk and hazard "
                     "sub-scores. Use for 'compare X and Y' questions."),
        parameters=_schema(
            properties={
                "hub_a": types.Schema(type=types.Type.STRING, enum=HUB_IDS),
                "hub_b": types.Schema(type=types.Type.STRING, enum=HUB_IDS),
                "hazards": types.Schema(type=types.Type.ARRAY,
                    items=types.Schema(type=types.Type.STRING, enum=HAZARD_ENUM),
                    description="Optional subset of hazards to focus on."),
            },
            required=["hub_a", "hub_b"],
        ),
    ),
    types.FunctionDeclaration(
        name="get_hub_metric",
        description=("Get a specific factual weather metric for one hub over a period. "
                     "Use for direct questions like 'what %% of days had snowfall'."),
        parameters=_schema(
            properties={
                "hub": types.Schema(type=types.Type.STRING, enum=HUB_IDS),
                "metric": types.Schema(type=types.Type.STRING, enum=METRIC_ENUM),
                "period": types.Schema(type=types.Type.STRING, enum=PERIOD_ENUM,
                    description="'last_year' (default) or 'window' (3-yr window)."),
            },
            required=["hub", "metric"],
        ),
    ),
    types.FunctionDeclaration(
        name="explain_hub_risk",
        description=("Explain WHY a hub's risk score is what it is: hazard breakdown "
                     "and the top contributing metrics. Use for 'why is X risky'."),
        parameters=_schema(
            properties={"hub": types.Schema(type=types.Type.STRING, enum=HUB_IDS)},
            required=["hub"],
        ),
    ),
    types.FunctionDeclaration(
        name="list_hubs",
        description="List all known hubs with their ids and regions.",
        parameters=_schema(properties={}),
    ),
]

GEMINI_TOOLS = [types.Tool(function_declarations=TOOL_DECLARATIONS)]


# --- Dispatch --------------------------------------------------------------
def dispatch(name: str, args: dict) -> dict:
    """Validate the model's tool arguments with Pydantic (strict, symmetric with
    AgentResponse), then execute against the deterministic service. Any bad input
    or runtime error becomes a clean error dict — it never crashes the loop."""
    model = TOOL_ARG_MODELS.get(name)
    if model is None:
        return {"error": f"Unknown tool '{name}'."}

    # Strict validation of the LLM -> tool boundary.
    try:
        a = model(**(args or {})).model_dump(exclude_none=True)
    except ValidationError as exc:
        first = exc.errors()[0]
        field = ".".join(str(p) for p in first.get("loc", ())) or "args"
        return {"error": f"Invalid argument '{field}' for '{name}': {first['msg']}."}

    try:
        if name == "rank_hubs":
            return service.rank_hubs(a.get("region"), a.get("hazard"), a.get("limit"))
        if name == "compare_hubs":
            return service.compare_hubs(a["hub_a"], a["hub_b"], a.get("hazards"))
        if name == "get_hub_metric":
            return service.get_metric(a["hub"], a["metric"], a.get("period", "last_year"))
        if name == "explain_hub_risk":
            return service.explain_hub(a["hub"])
        if name == "list_hubs":
            return {"hubs": service.list_hubs()}
        return {"error": f"Unknown tool '{name}'."}
    except Exception as exc:  # defensive: tool errors shouldn't crash the loop
        return {"error": f"Tool '{name}' failed: {exc}"}
