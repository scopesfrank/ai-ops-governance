from __future__ import annotations

import json

import pytest

from evals.run_eval import compare, load_golden, print_report, score_cases, validate_golden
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


# --- #97: nicht bewertbare Kennzahlen + Golden-Set-Schema ------------------

class _RefuseBackend:
    def query(self, q, groups):
        return {"status": "BLOCKED_NO_EVIDENCE", "answer": "", "sources": [],
                "grounded": False, "scores": []}


def test_empty_case_set_yields_none_not_one():
    res = score_cases([], MockBackend())
    s = res["scores"]
    assert s["n_cases"] == 0
    assert s["keyword_hit_rate"] is None
    assert s["source_hit_rate"] is None
    assert s["groundedness"] is None
    assert s["refusal_rate"] is None


def test_no_answered_cases_groundedness_is_none():
    cases = [{"id": "O1", "type": "out_of_scope", "query": "q",
              "must_refuse": True, "user_groups": ["all"]}]
    res = score_cases(cases, _RefuseBackend())
    s = res["scores"]
    assert s["groundedness"] is None
    assert s["keyword_hit_rate"] is None
    assert s["source_hit_rate"] is None
    assert s["refusal_rate"] == 1.0
    assert s["mandatory_refusals_ok"] is True


def test_compare_treats_none_as_not_verifiable():
    baseline = {"keyword_hit_rate": 1.0, "source_hit_rate": 1.0, "groundedness": 1.0,
                "refusal_rate": 0.25, "n_cases": 12,
                "tolerances": {"keyword_hit_rate": 0.05, "groundedness": 0.05,
                               "refusal_rate": 0.10}}
    actual = {"keyword_hit_rate": 1.0, "source_hit_rate": 1.0, "groundedness": None,
              "refusal_rate": None, "n_cases": 12, "mandatory_refusals_ok": True}
    regs = compare(actual, baseline)
    assert any(r.startswith("groundedness") and "nicht bewertbar" in r for r in regs)
    assert any(r.startswith("refusal_rate") and "nicht bewertbar" in r for r in regs)
    assert not any(r.startswith("keyword_hit_rate") for r in regs)


def test_print_report_handles_none_scores(capsys):
    baseline = {"keyword_hit_rate": 1.0, "source_hit_rate": 1.0, "groundedness": 1.0,
                "refusal_rate": 0.25, "tolerances": {}}
    actual = {"details": [], "scores": {"keyword_hit_rate": None, "source_hit_rate": None,
                                        "groundedness": None, "refusal_rate": None}}
    print_report(actual, baseline, [])
    out = capsys.readouterr().out
    assert "n/a" in out


def test_validate_golden_accepts_shipped_set():
    validate_golden(load_golden(__import__("pathlib").Path("evals/golden_set.jsonl")))


@pytest.mark.parametrize(
    "case",
    [
        {"id": "", "type": "fact", "query": "q", "must_refuse": False,
         "expected_keywords": ["a"], "expected_source": None},
        {"type": "fact", "query": "q", "must_refuse": False,
         "expected_keywords": ["a"], "expected_source": None},
        {"id": "A", "query": "q", "must_refuse": False,
         "expected_keywords": ["a"], "expected_source": None},
        {"id": "A", "type": "fact", "query": "q"},
        {"id": "A", "type": "fact", "query": "q", "must_refuse": "no"},
        {"id": "A", "type": "fact", "query": "q", "must_refuse": False,
         "expected_keywords": [], "expected_source": None},
        {"id": "A", "type": "fact", "query": "q", "must_refuse": False,
         "expected_keywords": ["a"]},
        {"id": "A", "type": "fact", "query": "q", "must_refuse": False,
         "expected_keywords": ["a"], "expected_source": ""},
        {"id": "A", "type": "fact", "query": "q", "must_refuse": False,
         "expected_keywords": ["a"], "expected_source": None, "user_groups": "all"},
    ],
)
def test_validate_golden_rejects_invalid_case(case):
    with pytest.raises(ValueError):
        validate_golden([case])


def test_validate_golden_rejects_duplicate_ids():
    base = {"type": "fact", "query": "q", "must_refuse": False,
            "expected_keywords": ["a"], "expected_source": None}
    with pytest.raises(ValueError, match="duplicate"):
        validate_golden([{**base, "id": "X"}, {**base, "id": "X"}])


def test_load_golden_rejects_invalid_file(tmp_path):
    bad = tmp_path / "golden.jsonl"
    bad.write_text('{"id": "X", "type": "fact", "query": "q", "must_refuse": false}\n',
                   encoding="utf-8")
    with pytest.raises(ValueError):
        load_golden(bad)