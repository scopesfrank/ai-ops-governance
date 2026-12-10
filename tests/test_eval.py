from __future__ import annotations

import json

from evals.run_eval import compare, load_golden, score_cases
from monitoring.rag_adapter import MockBackend


def test_golden_set_against_baseline_passes():
    cases = load_golden(__import__("pathlib").Path("evals/golden_set.jsonl"))
    result = score_cases(cases, MockBackend())
    baseline = json.loads(__import__("pathlib").Path("evals/baseline_scores.json").read_text(encoding="utf-8"))
    assert compare(result["scores"], baseline) == []
    assert result["mandatory_failures"] == []


def test_regression_detected_on_low_quality():
    cases = load_golden(__import__("pathlib").Path("evals/golden_set.jsonl"))
    result = score_cases(cases, MockBackend())
    good = result["scores"]
    baseline = dict(good)
    baseline["tolerances"] = {"keyword_hit_rate": 0.05, "source_hit_rate": 0.05,
                             "groundedness": 0.05, "refusal_rate": 0.10}
    # kuenstliche Regression
    bad = dict(good)
    bad["keyword_hit_rate"] = 0.10
    regs = compare(bad, baseline)
    assert any(r.startswith("keyword_hit_rate") for r in regs)


def test_mandatory_refusal_regression_detected():
    baseline = {"keyword_hit_rate": 1.0, "source_hit_rate": 1.0, "groundedness": 1.0,
                "refusal_rate": 0.2, "tolerances": {}}
    actual = dict(baseline)
    actual["mandatory_refusals_ok"] = False
    regs = compare(actual, baseline)
    assert any("Pflicht-Ablehnung" in r for r in regs)


def test_error_status_fails_must_refuse():
    class ErrBackend:
        def query(self, q, groups):
            return {"status": "ERROR", "answer": "", "sources": [], "grounded": False, "scores": []}

    cases = [{"id": "X", "type": "out_of_scope", "query": "q", "must_refuse": True, "user_groups": ["all"]}]
    res = score_cases(cases, ErrBackend())
    assert res["mandatory_failures"] == ["X"]
    assert res["scores"]["mandatory_refusals_ok"] is False


def test_n_cases_regression_detected():
    baseline = {"keyword_hit_rate": 1.0, "source_hit_rate": 1.0, "groundedness": 1.0,
                "refusal_rate": 0.2, "n_cases": 12, "tolerances": {}}
    actual = dict(baseline)
    actual["n_cases"] = 8
    assert any(r.startswith("n_cases") for r in compare(actual, baseline))