"""Hermetic unit tests for the risk-change alert diff logic (no network/DB)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.alerts import diff_scores


def _score(overall, winter=0.0, flood=0.0, wind=0.0, heat=0.0,
           band="moderate", name="Denver, CO"):
    return {
        "overall": overall,
        "band": band,
        "hub": {"name": name},
        "hazards": {"winter": winter, "flood": flood, "wind": wind, "heat": heat},
    }


def test_fires_when_delta_at_or_above_threshold():
    prev = {"denver": _score(40.0)}
    cur = {"denver": _score(46.0)}
    alerts = diff_scores(prev, cur, threshold=5.0)
    assert len(alerts) == 1
    assert alerts[0]["delta"] == 6.0
    assert alerts[0]["direction"] == "up"


def test_exact_threshold_fires():
    alerts = diff_scores({"d": _score(40.0)}, {"d": _score(45.0)}, threshold=5.0)
    assert len(alerts) == 1


def test_silent_below_threshold():
    alerts = diff_scores({"d": _score(40.0)}, {"d": _score(44.0)}, threshold=5.0)
    assert alerts == []


def test_silent_when_no_previous():
    # Hub newly scored (not in previous) -> no alert.
    alerts = diff_scores({}, {"d": _score(90.0)}, threshold=5.0)
    assert alerts == []


def test_negative_delta_direction():
    alerts = diff_scores({"d": _score(60.0)}, {"d": _score(50.0)}, threshold=5.0)
    assert alerts[0]["delta"] == -10.0
    assert alerts[0]["direction"] == "down"


def test_top_hazard_change_picks_biggest_mover():
    prev = {"d": _score(40.0, winter=20.0, flood=30.0)}
    cur = {"d": _score(50.0, winter=55.0, flood=32.0)}  # winter moved +35, flood +2
    alerts = diff_scores(prev, cur, threshold=5.0)
    thc = alerts[0]["top_hazard_change"]
    assert thc["hazard"] == "winter"
    assert thc["old"] == 20.0 and thc["new"] == 55.0


def test_multiple_alerts_sorted_by_magnitude():
    prev = {"a": _score(40.0), "b": _score(40.0)}
    cur = {"a": _score(46.0), "b": _score(60.0)}  # a +6, b +20
    alerts = diff_scores(prev, cur, threshold=5.0)
    assert [x["hub_id"] for x in alerts] == ["b", "a"]
