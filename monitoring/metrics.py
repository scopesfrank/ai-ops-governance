"""Kennzahlen eines rollierenden Fensters (Modul 1).

Definitionen:
- ``retrieval_similarity``: Mittel der besten Top-1-Cosine-Similarity je Anfrage.
- ``cutoff_hit_rate``: Anteil abgerufener Chunks mit Score >= Relevanz-Cutoff.
- ``groundedness``: Anteil belegter Antworten unter den *beantworteten* Anfragen.
- ``refusal_rate``: Anteil Ablehnungen (``BLOCKED_NO_EVIDENCE``) an allen Anfragen.
  Anstieg = Wissensluecke/Index-Problem; unerwarteter Abfall = Halluzinationsrisiko.
"""
from __future__ import annotations

from core.models import AnswerStatus, RetrievalRecord, WindowMetrics


def _safe_div(a: float, b: float) -> float:
    return a / b if b else 0.0


def compute_window_metrics(records: list[RetrievalRecord], cutoff: float = 0.45) -> WindowMetrics:
    n = len(records)
    if n == 0:
        return WindowMetrics(
            n=0, retrieval_similarity=0.0, cutoff_hit_rate=0.0, groundedness=0.0,
            refusal_rate=0.0, answered_rate=0.0, mean_latency_ms=0.0,
        )

    retrieval_similarity = _safe_div(sum(r.top_score for r in records), n)

    hit_ratios: list[float] = []
    for r in records:
        if r.scores:
            hit_ratios.append(sum(1 for s in r.scores if s >= cutoff) / len(r.scores))
        else:
            hit_ratios.append(0.0)
    cutoff_hit_rate = _safe_div(sum(hit_ratios), n)

    answered = [r for r in records if r.is_answered]
    groundedness = _safe_div(sum(1 for r in answered if r.grounded), len(answered)) if answered else 1.0

    refusals = sum(1 for r in records if r.is_refusal)
    refusal_rate = _safe_div(refusals, n)
    errors = sum(1 for r in records if r.status == AnswerStatus.ERROR)
    error_rate = _safe_div(errors, n)
    answered_rate = _safe_div(len(answered), n)
    mean_latency_ms = _safe_div(sum(r.latency_ms for r in records), n)

    return WindowMetrics(
        n=n,
        retrieval_similarity=retrieval_similarity,
        cutoff_hit_rate=cutoff_hit_rate,
        groundedness=groundedness,
        refusal_rate=refusal_rate,
        error_rate=error_rate,
        answered_rate=answered_rate,
        mean_latency_ms=mean_latency_ms,
    )
