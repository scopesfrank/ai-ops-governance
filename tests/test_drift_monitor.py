from __future__ import annotations

from core.config import HysteresisConfig, MetricThreshold, RelevanceConfig, Thresholds, WindowConfig
from core.models import AnswerStatus, GateState, RetrievalRecord
from monitoring.drift_monitor import evaluate_metric, evaluate_records

TH = Thresholds(
    window=WindowConfig(size=50),
    relevance=RelevanceConfig(cutoff=0.45),
    metrics={
        "retrieval_similarity": MetricThreshold(warn=0.60, critical=0.50, direction="below"),
        "groundedness": MetricThreshold(warn=0.85, critical=0.70, direction="below"),
        "refusal_rate": MetricThreshold(warn=0.30, critical=0.50, direction="above",
                                        warn_low=0.0, critical_low=0.0),
    },
    hysteresis=HysteresisConfig(recovery_margin=0.05),
)


def _recs(score, grounded=True, status=AnswerStatus.ANSWERED, n=10):
    return [RetrievalRecord(query="q", status=status, scores=[score], grounded=grounded) for _ in range(n)]


def test_healthy_open():
    snap = evaluate_records(_recs(1.0), TH)
    assert snap.state == GateState.OPEN
    assert snap.action_authorized and not snap.hard_block


def test_critical_jumps_closed():
    snap = evaluate_records(_recs(0.30), TH)  # < critical 0.50
    assert snap.state == GateState.CLOSED
    assert snap.hard_block and not snap.action_authorized


def test_warn_band_degraded():
    snap = evaluate_records(_recs(0.55), TH)  # zwischen critical 0.50 und warn 0.60
    assert snap.state == GateState.DEGRADED


def test_groundedness_drop_closed():
    recs = _recs(1.0, grounded=False, n=10)  # 0% belegt < critical 0.70
    snap = evaluate_records(recs, TH)
    assert snap.state == GateState.CLOSED


def test_refusal_spike_closed():
    recs = _recs(0.0, status=AnswerStatus.BLOCKED_NO_EVIDENCE, n=10)  # 100% Ablehnung
    snap = evaluate_records(recs, TH)
    assert snap.state == GateState.CLOSED


def test_hysteresis_requires_margin():
    spec = TH.metrics["retrieval_similarity"]
    # vorher DEGRADED, Wert 0.62 > warn 0.60, aber < warn+margin(0.65) -> bleibt DEGRADED
    ev = evaluate_metric("retrieval_similarity", 0.62, spec, GateState.DEGRADED, 0.05)
    assert ev.state == GateState.DEGRADED
    # ueber Margin -> OPEN
    ev2 = evaluate_metric("retrieval_similarity", 0.66, spec, GateState.DEGRADED, 0.05)
    assert ev2.state == GateState.OPEN


def test_low_bound_triggers_hallucination_risk():
    spec = MetricThreshold(warn=0.30, critical=0.50, direction="above",
                           warn_low=0.05, critical_low=0.02)
    ev = evaluate_metric("refusal_rate", 0.0, spec, None, 0.05)
    assert ev.state == GateState.CLOSED  # Abfall unter critical_low


def test_baseline_without_data():
    snap = evaluate_records([], TH)
    assert snap.state == GateState.BASELINE
    assert not snap.action_authorized