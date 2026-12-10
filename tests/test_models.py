from __future__ import annotations

from datetime import datetime, timezone

from core.models import AnswerStatus, GateState, RetrievalRecord, worst_state


def _rec(status=AnswerStatus.ANSWERED, scores=(1.0,), grounded=True):
    return RetrievalRecord(query="q", status=status, scores=list(scores), grounded=grounded)


def test_worst_state_ordering():
    assert worst_state([GateState.OPEN, GateState.DEGRADED]) == GateState.DEGRADED
    assert worst_state([GateState.OPEN, GateState.CLOSED, GateState.DEGRADED]) == GateState.CLOSED
    assert worst_state([GateState.OPEN]) == GateState.OPEN


def test_worst_state_baseline_when_empty():
    assert worst_state([]) == GateState.BASELINE
    assert worst_state([GateState.BASELINE]) == GateState.BASELINE


def test_record_properties():
    r = _rec(scores=(0.3, 0.9, 0.6))
    assert r.is_answered and not r.is_refusal
    assert r.top_score == 0.9
    assert abs(r.mean_score - (0.3 + 0.9 + 0.6) / 3) < 1e-9

    r2 = _rec(status=AnswerStatus.BLOCKED_NO_EVIDENCE, scores=())
    assert r2.is_refusal
    assert r2.top_score == 0.0 and r2.mean_score == 0.0


def test_record_default_ts_is_aware():
    r = _rec()
    assert r.ts.tzinfo is not None