from __future__ import annotations

from core.models import AnswerStatus, RetrievalRecord
from monitoring.metrics import compute_window_metrics


def test_empty_window():
    m = compute_window_metrics([])
    assert m.n == 0
    assert m.retrieval_similarity == 0.0


def test_healthy_window():
    recs = [
        RetrievalRecord(query="q", status=AnswerStatus.ANSWERED, scores=[0.9, 0.8], grounded=True),
        RetrievalRecord(query="q", status=AnswerStatus.ANSWERED, scores=[1.0], grounded=True),
    ]
    m = compute_window_metrics(recs, cutoff=0.45)
    assert m.n == 2
    assert m.retrieval_similarity == 0.95  # Mittel der Top-1: (0.9 + 1.0)/2
    assert m.groundedness == 1.0
    assert m.refusal_rate == 0.0
    assert m.answered_rate == 1.0
    assert m.cutoff_hit_rate == 1.0


def test_refusals_and_ungrounded():
    recs = [
        RetrievalRecord(query="q", status=AnswerStatus.BLOCKED_NO_EVIDENCE, scores=[0.2]),
        RetrievalRecord(query="q", status=AnswerStatus.ANSWERED, scores=[0.5], grounded=False),
        RetrievalRecord(query="q", status=AnswerStatus.ANSWERED, scores=[0.45], grounded=True),
    ]
    m = compute_window_metrics(recs, cutoff=0.45)
    assert abs(m.refusal_rate - 1 / 3) < 1e-9
    assert m.groundedness == 0.5  # 1 von 2 belegten Antworten
    # Chunk-Hit-Rate: 0/1 + 1/1 + 1/1 = 2/3
    assert abs(m.cutoff_hit_rate - 2 / 3) < 1e-9


def test_error_rate_measured():
    recs = [
        RetrievalRecord(query="q", status=AnswerStatus.ERROR, scores=[0.9]),
        RetrievalRecord(query="q", status=AnswerStatus.ANSWERED, scores=[0.9], grounded=True),
    ]
    m = compute_window_metrics(recs)
    assert m.error_rate == 0.5
    assert m.refusal_rate == 0.0