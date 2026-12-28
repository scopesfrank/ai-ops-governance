from __future__ import annotations

import pytest
from pydantic import ValidationError

from core.config import (
    HysteresisConfig,
    MetricThreshold,
    RelevanceConfig,
    Thresholds,
    WindowConfig,
    load_thresholds,
)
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


def test_zero_low_bound_is_disabled_even_with_hysteresis():
    # Default-Spec: warn_low/critical_low = 0.0 -> keine Untergrenze.
    # Vorher DEGRADED (Offset 0.05) darf refusal_rate=0.0 nicht nach CLOSED kippen.
    spec = TH.metrics["refusal_rate"]
    assert spec.warn_low == 0.0 and spec.critical_low == 0.0
    ev = evaluate_metric("refusal_rate", 0.0, spec, GateState.DEGRADED, 0.05)
    assert ev.state != GateState.CLOSED
    assert ev.state == GateState.OPEN


def test_zero_low_bound_matches_no_prev_state():
    spec = TH.metrics["refusal_rate"]
    ev_closed_prev = evaluate_metric("refusal_rate", 0.0, spec, GateState.DEGRADED, 0.05)
    ev_no_prev = evaluate_metric("refusal_rate", 0.0, spec, None, 0.05)
    assert ev_closed_prev.state == ev_no_prev.state


def test_enabled_low_bound_keeps_hysteresis_offset():
    # Explizit > 0 gesetzte Untergrenze muss weiter mit Offset arbeiten.
    spec = MetricThreshold(warn=0.30, critical=0.50, direction="above",
                           warn_low=0.10, critical_low=0.05)
    # warn_low+offset=0.15, critical_low+offset=0.10 -> 0.08 < 0.10 -> CLOSED
    ev = evaluate_metric("refusal_rate", 0.08, spec, GateState.DEGRADED, 0.05)
    assert ev.state == GateState.CLOSED
    # ohne Vorzustand: 0.08 > critical_low 0.05 und < warn_low 0.10 -> DEGRADED
    ev2 = evaluate_metric("refusal_rate", 0.08, spec, None, 0.05)
    assert ev2.state == GateState.DEGRADED


def test_baseline_without_data():
    snap = evaluate_records([], TH)
    assert snap.state == GateState.BASELINE
    assert not snap.action_authorized


def test_empty_metric_config_returns_baseline():
    th = Thresholds(
        window=WindowConfig(size=50),
        relevance=RelevanceConfig(cutoff=0.45),
        metrics={},
        hysteresis=HysteresisConfig(recovery_margin=0.05),
    )
    snap = evaluate_records(_recs(1.0, n=1), th)
    assert snap.state == GateState.BASELINE
    assert snap.window_n == 1
    assert not snap.action_authorized
    assert not snap.hard_block
    assert snap.metrics == []


def test_unmatched_metric_config_returns_baseline():
    th = Thresholds(
        window=WindowConfig(size=50),
        relevance=RelevanceConfig(cutoff=0.45),
        metrics={"unknown_metric": MetricThreshold(warn=0.5, critical=0.3, direction="below")},
        hysteresis=HysteresisConfig(recovery_margin=0.05),
    )
    snap = evaluate_records(_recs(1.0, n=1), th)
    assert snap.state == GateState.BASELINE
    assert snap.window_n == 1


def test_shipped_thresholds_yaml_loads():
    th = load_thresholds()
    assert "retrieval_similarity" in th.metrics
    assert th.metrics["retrieval_similarity"].direction == "below"
    assert th.metrics["retrieval_similarity"].critical < th.metrics["retrieval_similarity"].warn
    assert th.metrics["refusal_rate"].warn < th.metrics["refusal_rate"].critical


def test_below_direction_rejects_inverted_thresholds():
    # direction=below: critical 0.70 > warn 0.50 wuerde die Zustandslogik invertieren.
    with pytest.raises(ValidationError):
        MetricThreshold(warn=0.50, critical=0.70, direction="below")


def test_above_direction_rejects_inverted_thresholds():
    with pytest.raises(ValidationError):
        MetricThreshold(warn=0.70, critical=0.50, direction="above")


def test_equal_thresholds_rejected():
    with pytest.raises(ValidationError):
        MetricThreshold(warn=0.50, critical=0.50, direction="below")
    with pytest.raises(ValidationError):
        MetricThreshold(warn=0.50, critical=0.50, direction="above")


def test_low_bound_rejects_inverted_order():
    with pytest.raises(ValidationError):
        MetricThreshold(warn=0.30, critical=0.50, direction="above",
                        warn_low=0.05, critical_low=0.10)


def test_low_bound_valid_order_and_zero_default_accepted():
    spec = MetricThreshold(warn=0.30, critical=0.50, direction="above",
                           warn_low=0.10, critical_low=0.05)
    assert spec.critical_low < spec.warn_low
    # 0.0/0.0 ist der Default "keine Untergrenze" und bleibt gueltig.
    spec2 = MetricThreshold(warn=0.30, critical=0.50, direction="above",
                            warn_low=0.0, critical_low=0.0)
    assert spec2.warn_low == 0.0 and spec2.critical_low == 0.0


def test_invalid_thresholds_rejected_through_config_load(tmp_path):
    bad = tmp_path / "thresholds.yaml"
    bad.write_text(
        "window:\n  size: 50\n"
        "metrics:\n"
        "  groundedness:\n    warn: 0.50\n    critical: 0.70\n    direction: below\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError):
        load_thresholds(bad)