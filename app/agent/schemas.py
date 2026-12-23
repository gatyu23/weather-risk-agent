"""Structured I/O contracts between the LLM and our code.

- Enum vocabularies constrain tool arguments (hub ids, regions, hazards, …).
- `AgentResponse` is the JSON schema the LLM's FINAL answer must satisfy; it is
  enforced via Gemini `response_schema` and re-validated here with Pydantic.
"""
from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from app.config import HAZARDS, load_hubs
from app.scoring.query import SUPPORTED_METRICS

_HUBS = load_hubs()
HUB_IDS = [h["id"] for h in _HUBS]
REGIONS = sorted({h["region"] for h in _HUBS})
HAZARD_ENUM = list(HAZARDS)
METRIC_ENUM = list(SUPPORTED_METRICS)
PERIOD_ENUM = ["last_year", "window"]

# Compact id->name map injected into the system prompt so the model can resolve
# free-text hub mentions ("Dallas hub") to canonical ids.
HUB_DIRECTORY = {h["id"]: h["name"] for h in _HUBS}

# --- Dynamic str-enums (single source of truth = hubs.json / config) --------
# Used to strictly validate tool-call arguments with Pydantic, symmetric with the
# AgentResponse validation on the model's final answer.
HubId = Enum("HubId", {v: v for v in HUB_IDS}, type=str)
Region = Enum("Region", {v: v for v in REGIONS}, type=str)
Hazard = Enum("Hazard", {v: v for v in HAZARD_ENUM}, type=str)
Metric = Enum("Metric", {v: v for v in METRIC_ENUM}, type=str)
Period = Enum("Period", {v: v for v in PERIOD_ENUM}, type=str)


class _ArgsModel(BaseModel):
    # Reject unknown args; serialize enums back to plain strings for the service.
    model_config = ConfigDict(extra="forbid", use_enum_values=True)


class RankHubsArgs(_ArgsModel):
    region: Optional[Region] = None
    hazard: Optional[Hazard] = None
    limit: Optional[int] = Field(default=None, ge=1)


class CompareHubsArgs(_ArgsModel):
    hub_a: HubId
    hub_b: HubId
    hazards: Optional[list[Hazard]] = None


class GetHubMetricArgs(_ArgsModel):
    hub: HubId
    metric: Metric
    period: Period = Period("last_year")


class ExplainHubRiskArgs(_ArgsModel):
    hub: HubId


class ListHubsArgs(_ArgsModel):
    pass


# tool name -> argument model, consumed by tools.dispatch for strict validation.
TOOL_ARG_MODELS: dict[str, type[_ArgsModel]] = {
    "rank_hubs": RankHubsArgs,
    "compare_hubs": CompareHubsArgs,
    "get_hub_metric": GetHubMetricArgs,
    "explain_hub_risk": ExplainHubRiskArgs,
    "list_hubs": ListHubsArgs,
}


class MetricCited(BaseModel):
    label: str = Field(description="What the number measures, e.g. 'snow days/yr'")
    value: str = Field(description="The value as a string with units, e.g. '17 days'")
    hub: str = Field(default="",
                     description="Hub name the metric belongs to, or '' if general")


class AgentResponse(BaseModel):
    """The agent's final, structured answer. All lists may be empty (e.g. for an
    out-of-scope refusal, which cites nothing)."""
    answer: str = Field(description="Conversational answer grounded in tool data")
    hubs_referenced: list[str] = Field(
        default_factory=list, description="Hub names discussed in this answer")
    metrics_cited: list[MetricCited] = Field(
        default_factory=list,
        description="Specific numbers used, each traceable to a tool result")
    assumptions: list[str] = Field(
        default_factory=list,
        description="Assumptions or uncertainty the user should know about")
    follow_ups: list[str] = Field(
        default_factory=list,
        description="2-3 natural follow-up questions the user might ask next")
