"""Hermetic unit tests — no network, no live APIs, no LLM key required.

Covers the deterministic scoring core (engine + kpi), period-metric math
(leap year), strict tool-argument validation, and session-history truncation.
Run: `pytest tests/`  (keep run_eval.py as the integration suite).
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agent import orchestrator, tools
from app.agent.schemas import (
    CompareHubsArgs,
    GetHubMetricArgs,
    RankHubsArgs,
)
from app.data import open_meteo
from app.scoring import engine, query
from app.scoring.kpi import extract_metrics

ALL_METRIC_KEYS = [
    "snow_days", "max_snowfall_cm", "freezing_days",
    "heavy_precip_days", "max_precip_mm", "discharge_ratio",
    "max_gust_kmh", "high_gust_days", "coastal_exposure",
    "hot_days", "max_temp_c",
]


def zero_metrics(**overrides) -> dict:
    m = {k: 0.0 for k in ALL_METRIC_KEYS}
    m["discharge_ratio"] = 1.0  # neutral
    m.update(overrides)
    return m


# --- linear_norm clamping & degenerate ramp --------------------------------
def test_linear_norm_clamps_low_and_high():
    assert engine.linear_norm(-5, 0, 100) == 0.0
    assert engine.linear_norm(999, 0, 100) == 100.0
    assert engine.linear_norm(50, 0, 100) == 50.0


def test_linear_norm_hi_equals_lo():
    assert engine.linear_norm(5, 10, 10) == 0.0  # no divide-by-zero


# --- engine.score_from_metrics ---------------------------------------------
def test_all_zero_metrics_scores_zero_low_band():
    r = engine.score_from_metrics(zero_metrics())
    assert r["overall"] == 0.0
    assert r["band"] == "low"
    assert all(v == 0.0 for v in r["hazards"].values())


def test_scores_bounded_0_100_on_extreme_input():
    huge = zero_metrics(**{k: 1e9 for k in ALL_METRIC_KEYS})
    r = engine.score_from_metrics(huge)
    assert 0.0 <= r["overall"] <= 100.0
    for v in r["hazards"].values():
        assert 0.0 <= v <= 100.0


def test_weights_blend_to_overall():
    # winter hazard maxed, others zero -> overall == winter_weight * 100
    m = zero_metrics(snow_days=1000, max_snowfall_cm=1000, freezing_days=1000)
    r = engine.score_from_metrics(m)
    assert r["hazards"]["winter"] == 100.0
    assert r["overall"] == pytest.approx(30.0, abs=0.1)  # winter weight 0.30


# --- kpi.extract_metrics edge cases ----------------------------------------
def test_empty_series_yields_zeros():
    m = extract_metrics({"hurricane_coast": False}, {}, {}, years=3)
    assert m["snow_days"] == 0.0
    assert m["max_temp_c"] == 0.0
    assert m["discharge_ratio"] == 1.0  # neutral when no flood data


def test_all_null_values_are_ignored():
    archive = {"snowfall_sum": [None, None, None],
               "temperature_2m_max": [None, None]}
    m = extract_metrics({"hurricane_coast": False}, archive, {}, years=1)
    assert m["snow_days"] == 0.0
    assert m["max_temp_c"] == 0.0


def test_hurricane_coast_flag_drives_coastal_exposure():
    inland = extract_metrics({"hurricane_coast": False}, {}, {}, years=3)
    gulf = extract_metrics({"hurricane_coast": True}, {}, {}, years=3)
    assert inland["coastal_exposure"] == 0.0
    assert gulf["coastal_exposure"] == 100.0
    # and it flows through to the wind sub-score (coastal weight 0.30 -> +30)
    assert engine.score_from_metrics(gulf)["hazards"]["wind"] == pytest.approx(30.0, abs=0.1)
    assert engine.score_from_metrics(inland)["hazards"]["wind"] == 0.0


def test_pacific_coastal_hub_is_not_hurricane_exposed():
    # A hub flagged coastal but NOT hurricane_coast (e.g. Seattle/LA) scores 0.
    m = extract_metrics({"coastal": True, "hurricane_coast": False}, {}, {}, years=3)
    assert m["coastal_exposure"] == 0.0


# --- query.period_metric leap-year denominator (monkeypatched, offline) -----
def test_percent_uses_actual_day_count_leap_year(monkeypatch):
    # 2024 is a leap year: 366 days, 36 of them with snowfall.
    series = [2.0] * 36 + [0.0] * 330
    assert len(series) == 366
    monkeypatch.setattr(open_meteo, "fetch_archive",
                        lambda hub, start, end: {"snowfall_sum": series})
    out = query.period_metric({"name": "Test"}, "snowfall_days", "last_year")
    assert out["total_days"] == 366
    assert out["count"] == 36
    assert out["percent_of_days"] == pytest.approx(36 / 366 * 100, abs=0.1)


def test_percent_non_leap_year(monkeypatch):
    series = [5.0] * 20 + [0.0] * 345  # 365 days
    monkeypatch.setattr(open_meteo, "fetch_archive",
                        lambda hub, start, end: {"snowfall_sum": series})
    out = query.period_metric({"name": "Test"}, "snowfall_days", "last_year")
    assert out["total_days"] == 365
    assert out["percent_of_days"] == pytest.approx(20 / 365 * 100, abs=0.1)


# --- strict tool-argument validation ---------------------------------------
def test_rank_hubs_args_valid_and_optional():
    a = RankHubsArgs(region="Midwest", hazard="winter").model_dump(exclude_none=True)
    assert a == {"region": "Midwest", "hazard": "winter"}
    assert RankHubsArgs().model_dump(exclude_none=True) == {}  # all optional


def test_invalid_enum_rejected():
    with pytest.raises(Exception):
        RankHubsArgs(hazard="earthquake")
    with pytest.raises(Exception):
        GetHubMetricArgs(hub="denver", metric="humidity")
    with pytest.raises(Exception):
        CompareHubsArgs(hub_a="denver", hub_b="atlantis")


def test_missing_required_arg_rejected():
    with pytest.raises(Exception):
        CompareHubsArgs(hub_a="denver")  # hub_b missing


def test_dispatch_returns_clean_error_on_bad_args():
    out = tools.dispatch("get_hub_metric", {"hub": "denver", "metric": "humidity"})
    assert "error" in out and "metric" in out["error"]
    out2 = tools.dispatch("explain_hub_risk", {"hub": "boston"})  # unknown hub id
    assert "error" in out2


# --- session history truncation --------------------------------------------
def _user(text):
    return orchestrator.types.Content(
        role="user", parts=[orchestrator.types.Part(text=text)])


def _model(text):
    return orchestrator.types.Content(
        role="model", parts=[orchestrator.types.Part(text=text)])


def _func_response():
    part = orchestrator.types.Part.from_function_response(
        name="rank_hubs", response={"result": {"ok": True}})
    return orchestrator.types.Content(role="user", parts=[part])


def test_truncate_keeps_last_n_turns_on_user_boundary():
    history = []
    # Build 12 turns, each: user msg -> func-response -> model answer.
    for i in range(12):
        history += [_user(f"q{i}"), _func_response(), _model(f"a{i}")]
    orchestrator._truncate_history(history)

    starts = [c for c in history if orchestrator._is_user_message(c)]
    assert len(starts) == orchestrator.MAX_HISTORY_TURNS
    # First retained content must be a user message (no orphaned func-response).
    assert orchestrator._is_user_message(history[0])
    # Oldest retained user turn is q(12 - MAX_HISTORY_TURNS).
    first_kept = 12 - orchestrator.MAX_HISTORY_TURNS
    assert history[0].parts[0].text == f"q{first_kept}"


def test_truncate_noop_when_under_cap():
    history = [_user("q0"), _func_response(), _model("a0")]
    orchestrator._truncate_history(history)
    assert len(history) == 3
