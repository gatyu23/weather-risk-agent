"""Evaluation runner.

    python eval/run_eval.py            # deterministic + (if key set) agent cases
    python eval/run_eval.py --det      # deterministic only

Deterministic cases assert the scoring engine's outputs directly, so they are
exact and reproducible. Agent cases check that the LLM selects the right tool and
grounds its answer in the correct hub(s); they run only when GEMINI_API_KEY is set.
Exit code is non-zero if any case fails.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import GEMINI_API_KEY
from app.db import store
from app.scoring import service

EVAL_FILE = Path(__file__).resolve().parent / "eval_set.json"


def _ok(cond: bool) -> str:
    return "PASS" if cond else "FAIL"


def run_deterministic(cases: list[dict]) -> list[bool]:
    results = []
    print("Deterministic checks (scoring engine)\n" + "-" * 60)
    for c in cases:
        kind = c["kind"]
        try:
            if kind == "ranking_top":
                r = service.rank_hubs(c.get("region"), c.get("hazard"))
                got = r["ranking"][0]["hub_id"]
                passed = got == c["expected_top"]
                detail = f"top={got} (want {c['expected_top']})"
            elif kind == "hazard_leader":
                scored = service._all_scored()
                got = max(scored, key=lambda s: s["hazards"][c["hazard"]])["id"]
                passed = got == c["expected_hub"]
                detail = f"leader={got} (want {c['expected_hub']})"
            elif kind == "hazard_score":
                s = service._ensure_scored(c["hub"])
                val = s["hazards"][c["hazard"]]
                passed = abs(val - c["expected"]) <= c["tol"]
                detail = f"{c['hazard']}={val} (want {c['expected']}±{c['tol']})"
            elif kind == "metric_value":
                m = service.get_metric(c["hub"], c["metric"], c["period"])
                val = m[c["field"]]
                passed = abs(val - c["expected"]) <= c["tol"]
                detail = f"{c['field']}={val} (want {c['expected']}±{c['tol']})"
            elif kind == "compare_hazard":
                cmp = service.compare_hubs(c["hub_a"], c["hub_b"], [c["hazard"]])
                got = cmp["higher_risk_by"][c["hazard"]]
                passed = got == c["expected_higher"]
                detail = f"higher={got} (want {c['expected_higher']})"
            else:
                passed, detail = False, f"unknown kind '{kind}'"
        except Exception as exc:
            passed, detail = False, f"error: {exc}"
        results.append(passed)
        print(f"  [{_ok(passed)}] {c['id']:<28} {c['description']}\n"
              f"         -> {detail}")
    return results


def run_agent(cases: list[dict]) -> list[bool]:
    from app.agent import orchestrator  # imported here so --det needs no SDK key

    results = []
    print("\nAgent checks (LLM tool-selection + grounding)\n" + "-" * 60)
    for c in cases:
        try:
            out = orchestrator.chat(f"eval-{c['id']}", c["question"])
            tools_used = {t["tool"] for t in out["tool_calls"]}
            answer = out["response"]["answer"]
            refs = " ".join(out["response"]["hubs_referenced"]) + " " + answer
            tool_ok = all(t in tools_used for t in c["expect_tools"])
            hub_ok = all(h.lower() in refs.lower() for h in c["expect_hubs"])
            passed = tool_ok and hub_ok and bool(answer.strip())
            detail = (f"tools={sorted(tools_used)} "
                      f"(want {c['expect_tools']}); hubs_ok={hub_ok}")
        except Exception as exc:
            passed, detail = False, f"error: {exc}"
        results.append(passed)
        print(f"  [{_ok(passed)}] {c['id']:<28} {c['question']}\n"
              f"         -> {detail}")
    return results


def main() -> None:
    det_only = "--det" in sys.argv
    data = json.loads(EVAL_FILE.read_text())

    # Ensure tables exist; if the DB has no scores yet, the service scores live.
    store.init_db()

    results = run_deterministic(data["deterministic"])

    if det_only:
        print("\n(--det: skipping agent cases)")
    elif not GEMINI_API_KEY:
        print("\nAgent checks SKIPPED: set GEMINI_API_KEY to run them.")
    else:
        results += run_agent(data["agent"])

    passed = sum(results)
    total = len(results)
    print("\n" + "=" * 60)
    print(f"RESULT: {passed}/{total} passed")
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
