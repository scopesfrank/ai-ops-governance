from __future__ import annotations

import json
import sqlite3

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
from monitoring import gate_bridge
from monitoring.drift_monitor import DriftMonitor, evaluate_metric, evaluate_records
from monitoring.metrics import compute_window_metrics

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


# --- Persistenz DriftMonitor (#17, #91) -----------------------------------

TH_SMALL = Thresholds(
    window=WindowConfig(size=2),
    relevance=RelevanceConfig(cutoff=0.45),
    metrics=TH.metrics,
    hysteresis=HysteresisConfig(recovery_margin=0.05),
)


def _monitor(tmp_path, thresholds=TH):
    return DriftMonitor(
        thresholds=thresholds,
        db_path=tmp_path / "metrics.sqlite",
        gate_path=tmp_path / "gate_state.json",
        key_path=tmp_path / "gate.key",
    )


def _sample_row(tmp_path):
    with sqlite3.connect(tmp_path / "metrics.sqlite") as c:
        return c.execute(
            "SELECT n, retrieval_similarity, cutoff_hit_rate, groundedness, refusal_rate,"
            " error_rate, answered_rate, mean_latency_ms, gate_state"
            " FROM metric_samples ORDER BY seq DESC LIMIT 1"
        ).fetchone()


def test_metric_samples_persist_real_values(tmp_path):
    mon = _monitor(tmp_path)
    recs = [
        RetrievalRecord(query="q", status=AnswerStatus.ANSWERED, scores=[0.9, 0.5],
                        grounded=True, latency_ms=100.0),
        RetrievalRecord(query="q", status=AnswerStatus.ANSWERED, scores=[0.2],
                        grounded=False, latency_ms=300.0),
        RetrievalRecord(query="q", status=AnswerStatus.BLOCKED_NO_EVIDENCE, scores=[0.0],
                        latency_ms=50.0),
        RetrievalRecord(query="q", status=AnswerStatus.ERROR, scores=[], latency_ms=200.0),
    ]
    mon.add_records(recs)
    snap = mon.evaluate(update_gate=False)
    assert snap.state == GateState.CLOSED

    expected = compute_window_metrics(recs, cutoff=0.45)
    row = _sample_row(tmp_path)
    assert list(row[:8]) == pytest.approx([
        expected.n, expected.retrieval_similarity, expected.cutoff_hit_rate,
        expected.groundedness, expected.refusal_rate, expected.error_rate,
        expected.answered_rate, expected.mean_latency_ms,
    ])
    assert row[8] == snap.state.value
    # Die frueher pauschal 0.0 gesetzten Werte sind jetzt echt:
    assert row[2] == pytest.approx(0.25)  # cutoff_hit_rate (1 von 4 Anfragen komplett >= 0.45)
    assert row[5] == pytest.approx(0.25)  # error_rate
    assert row[6] == pytest.approx(0.5)  # answered_rate
    assert row[7] == pytest.approx(162.5)  # mean_latency_ms


def test_metric_samples_migration_adds_error_rate(tmp_path):
    db = tmp_path / "metrics.sqlite"
    with sqlite3.connect(db) as c:
        c.execute(
            """CREATE TABLE metric_samples (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT, n INTEGER, retrieval_similarity REAL, cutoff_hit_rate REAL,
                groundedness REAL, refusal_rate REAL, answered_rate REAL,
                mean_latency_ms REAL, gate_state TEXT
            )"""
        )
    mon = _monitor(tmp_path)
    mon.add_record(RetrievalRecord(query="q", status=AnswerStatus.ERROR, scores=[0.1]))
    mon.evaluate(update_gate=False)

    with sqlite3.connect(db) as c:
        cols = {row[1] for row in c.execute("PRAGMA table_info(metric_samples)").fetchall()}
    assert "error_rate" in cols
    assert _sample_row(tmp_path)[5] == pytest.approx(1.0)


def test_second_evaluate_uses_prev_states(tmp_path):
    mon = _monitor(tmp_path, TH_SMALL)
    mon.add_records(_recs(0.55, n=2))  # DEGRADED (warn 0.60, critical 0.50)
    assert mon.evaluate(update_gate=False).state == GateState.DEGRADED
    assert mon._prev_states()["retrieval_similarity"] == GateState.DEGRADED

    # 0.62 > warn 0.60, aber < warn + recovery_margin (0.65): bleibt DEGRADED.
    mon.add_records(_recs(0.62, n=2))
    assert mon.evaluate(update_gate=False).state == GateState.DEGRADED

    # 0.70 ueber der Hysterese-Marge: erholt sich nach OPEN.
    mon.add_records(_recs(0.70, n=2))
    assert mon.evaluate(update_gate=False).state == GateState.OPEN


def test_gate_state_written_and_verified(tmp_path):
    mon = _monitor(tmp_path, TH_SMALL)
    mon.add_records(_recs(0.55, n=2))
    snap = mon.evaluate()

    gate_path = tmp_path / "gate_state.json"
    assert gate_path.exists()
    stored = gate_bridge.read_gate_state(gate_path)
    assert stored["state"] == snap.state.value == "DEGRADED"
    key = gate_bridge.load_or_create_key(tmp_path / "gate.key")
    assert gate_bridge.verify_contract(stored, key) is True
    hist = gate_bridge.verify_history(path=tmp_path / "gate_history.jsonl", key=key)
    assert hist["ok"] is True


def test_reload_after_restart_keeps_state_and_history(tmp_path):
    mon1 = _monitor(tmp_path, TH_SMALL)
    mon1.add_records(_recs(0.55, n=2))
    mon1.evaluate()
    mon1.add_records(_recs(0.70, n=2))
    assert mon1.evaluate().state == GateState.OPEN

    # "Neustart": neue Instanz auf derselben DB, Prev-State bleibt erhalten.
    mon2 = _monitor(tmp_path, TH_SMALL)
    with sqlite3.connect(tmp_path / "metrics.sqlite") as c:
        n_samples = c.execute("SELECT COUNT(*) FROM metric_samples").fetchone()[0]
        n_records = c.execute("SELECT COUNT(*) FROM records").fetchone()[0]
    assert n_samples == 2 and n_records == 4
    assert mon2._prev_states()["retrieval_similarity"] == GateState.OPEN
    assert len(mon2._load_window(TH_SMALL.window.size)) == 2

    # Gate-Contract setzt die Sequenz nach Neustart fort.
    stored = json.loads((tmp_path / "gate_state.json").read_text(encoding="utf-8"))
    assert stored["sequence"] == 2
    mon2.add_records(_recs(0.55, n=2))
    assert mon2.evaluate().state == GateState.DEGRADED
    stored = json.loads((tmp_path / "gate_state.json").read_text(encoding="utf-8"))
    assert stored["sequence"] == 3