"""Drift- & Qualitaetsmonitoring mit Zustandsmaschine OPEN/DEGRADED/CLOSED.

Der ``DriftMonitor`` haelt ein rollierendes Fenster (letzte N Anfragen) in
SQLite (Zeitreihe) und wertet es gegen ``config/thresholds.yaml`` aus.
- SCHWELLE ``warn``     -> DEGRADED
- SCHWELLE ``critical`` -> CLOSED (Gate blockt, Hermes-Contract wird aktualisiert)
- Hysterese (``recovery_margin``): Erholung muss die Schwelle passieren.

Reine Bewertungslogik (``evaluate_records``) ist testbar ohne Persistenz;
der ``DriftMonitor`` ergaenzt Persistenz + Gate-Export.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from core.config import RUNTIME_DIR, Thresholds, load_thresholds
from core.models import (
    GateSnapshot,
    GateState,
    MetricEvaluation,
    MetricThreshold,
    RetrievalRecord,
    WindowMetrics,
    worst_state,
)
from monitoring import gate_bridge
from monitoring.metrics import compute_window_metrics

_DEGRADED_OR_WORSE = (GateState.DEGRADED, GateState.CLOSED)


def _bound_state(value: float, warn: float, critical: float, direction: str, offset: float) -> GateState:
    if direction == "below":
        w, c = warn + offset, critical + offset
        if value < c:
            return GateState.CLOSED
        if value < w:
            return GateState.DEGRADED
        return GateState.OPEN
    w, c = warn - offset, critical - offset
    if value > c:
        return GateState.CLOSED
    if value > w:
        return GateState.DEGRADED
    return GateState.OPEN


def _low_bound_state(value: float, warn_low: float, critical_low: float, offset: float) -> GateState:
    """Untergrenze: zu niedriger Wert ist schlecht (z. B. Refusal-Abfall)."""
    w, c = warn_low + offset, critical_low + offset
    if value < c:
        return GateState.CLOSED
    if value < w:
        return GateState.DEGRADED
    return GateState.OPEN


def _low_bound_enabled(spec: MetricThreshold) -> bool:
    """Untergrenze gilt nur, wenn beide Schwellen explizit > 0 gesetzt sind.

    0.0 ist der Default in ``config/thresholds.yaml`` und bedeutet "keine
    Untergrenze": eine Rate von 0.0 ist fuer sich genommen gesund und darf
    nicht durch den Hysterese-Offset in DEGRADED/CLOSED kippen.
    """
    return (
        spec.warn_low is not None
        and spec.critical_low is not None
        and spec.warn_low > 0.0
        and spec.critical_low > 0.0
    )


def evaluate_metric(
    name: str,
    value: float,
    spec: MetricThreshold,
    prev_state: GateState | None,
    margin: float,
) -> MetricEvaluation:
    offset = margin if prev_state in _DEGRADED_OR_WORSE else 0.0
    states = [_bound_state(value, spec.warn, spec.critical, spec.direction, offset)]
    low_enabled = _low_bound_enabled(spec)
    if low_enabled:
        states.append(_low_bound_state(value, spec.warn_low, spec.critical_low, offset))
    state = worst_state(states)
    reason = f"{name}={value:.3f} -> {state.value} (warn={spec.warn}, crit={spec.critical}"
    if low_enabled:
        reason += f", low={spec.critical_low}..{spec.warn_low}"
    reason += ")"
    return MetricEvaluation(
        name=name, value=value, state=state, reason=reason,
        warn=spec.warn, critical=spec.critical, direction=spec.direction,
    )


def _metric_values(records: list[RetrievalRecord], cutoff: float) -> dict[str, float]:
    m = compute_window_metrics(records, cutoff=cutoff)
    return {
        "retrieval_similarity": m.retrieval_similarity,
        "groundedness": m.groundedness,
        "refusal_rate": m.refusal_rate,
        "error_rate": m.error_rate,
    }


def evaluate_records(
    records: list[RetrievalRecord],
    thresholds: Thresholds,
    prev_states: dict[str, GateState] | None = None,
    window_size: int | None = None,
) -> GateSnapshot:
    """Bewertet ein Fenster rein funktional (ohne Persistenz)."""
    prev_states = prev_states or {}
    wsize = window_size if window_size is not None else thresholds.window.size
    if not records:
        return GateSnapshot(
            state=GateState.BASELINE, action_authorized=False, hard_block=False,
            reason="no data yet (BASELINE)", window_size=wsize, window_n=0,
        )

    values = _metric_values(records, thresholds.relevance.cutoff)
    evals: list[MetricEvaluation] = []
    for name, spec in thresholds.metrics.items():
        if name not in values:
            continue
        evals.append(
            evaluate_metric(name, values[name], spec, prev_states.get(name), thresholds.hysteresis.recovery_margin)
        )

    if not evals:
        return GateSnapshot(
            state=GateState.BASELINE, action_authorized=False, hard_block=False,
            reason="no metric configuration (BASELINE)", metrics=[],
            window_size=wsize, window_n=len(records),
        )

    state = worst_state([e.state for e in evals])
    if state == GateState.OPEN:
        reason = "all metrics healthy -> OPEN"
    else:
        worst = max(evals, key=lambda e: 0 if e.state == GateState.OPEN else (2 if e.state == GateState.CLOSED else 1))
        reason = worst.reason
    return GateSnapshot(
        state=state,
        action_authorized=(state == GateState.OPEN),
        hard_block=(state == GateState.CLOSED),
        reason=reason,
        metrics=evals,
        window_size=wsize,
        window_n=len(records),
    )


class DriftMonitor:
    """Persistierender Monitor: rollierendes Fenster + Zeitreihe + Gate-Export."""

    def __init__(
        self,
        thresholds: Thresholds | None = None,
        db_path: str | Path | None = None,
        gate_path: str | Path | None = None,
        key_path: str | Path | None = None,
    ) -> None:
        self.thresholds = thresholds or load_thresholds()
        self.db_path = Path(db_path or (RUNTIME_DIR / "metrics.sqlite"))
        self.gate_path = Path(gate_path or (RUNTIME_DIR / "gate_state.json"))
        self.key_path = Path(key_path or (RUNTIME_DIR / "gate.key"))
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def _init_db(self) -> None:
        with self._conn() as c:
            c.execute(
                """CREATE TABLE IF NOT EXISTS records (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT, query TEXT, user TEXT, groups TEXT, status TEXT,
                    scores TEXT, grounded INTEGER, sources TEXT, chunk_ids TEXT, latency_ms REAL
                )"""
            )
            c.execute(
                """CREATE TABLE IF NOT EXISTS metric_samples (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT, n INTEGER, retrieval_similarity REAL, cutoff_hit_rate REAL,
                    groundedness REAL, refusal_rate REAL, error_rate REAL,
                    answered_rate REAL, mean_latency_ms REAL, gate_state TEXT
                )"""
            )
            # Migration: aeltere DBs kennen die Spalte error_rate noch nicht.
            cols = {row[1] for row in c.execute("PRAGMA table_info(metric_samples)").fetchall()}
            if "error_rate" not in cols:
                c.execute("ALTER TABLE metric_samples ADD COLUMN error_rate REAL DEFAULT 0.0")
            c.execute(
                """CREATE TABLE IF NOT EXISTS gate_metric_state (metric TEXT PRIMARY KEY, state TEXT, updated_ts TEXT)"""
            )

    def add_record(self, rec: RetrievalRecord) -> int:
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO records (ts, query, user, groups, status, scores, grounded, sources, chunk_ids, latency_ms)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    rec.ts.isoformat(), rec.query, rec.user, json.dumps(rec.groups),
                    rec.status.value, json.dumps(rec.scores), 1 if rec.grounded else 0,
                    json.dumps(rec.sources), json.dumps(rec.chunk_ids), rec.latency_ms,
                ),
            )
            return int(cur.lastrowid)

    def add_records(self, recs: list[RetrievalRecord]) -> int:
        last = 0
        for r in recs:
            last = self.add_record(r)
        return last

    def _load_window(self, size: int) -> list[RetrievalRecord]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT ts, query, user, groups, status, scores, grounded, sources, chunk_ids, latency_ms"
                " FROM records ORDER BY seq DESC LIMIT ?",
                (size,),
            ).fetchall()
        rows.reverse()  # chronologisch
        out: list[RetrievalRecord] = []
        for ts, query, user, groups, status, scores, grounded, sources, chunk_ids, latency in rows:
            out.append(
                RetrievalRecord(
                    ts=ts, query=query, user=user, groups=json.loads(groups), status=status,
                    scores=json.loads(scores), grounded=bool(grounded), sources=json.loads(sources),
                    chunk_ids=json.loads(chunk_ids), latency_ms=latency,
                )
            )
        return out

    def _prev_states(self) -> dict[str, GateState]:
        with self._conn() as c:
            rows = c.execute("SELECT metric, state FROM gate_metric_state").fetchall()
        return {m: GateState(s) for m, s in rows}

    def _save_states(self, evals: list[MetricEvaluation]) -> None:
        with self._conn() as c:
            for e in evals:
                c.execute(
                    "INSERT INTO gate_metric_state (metric, state, updated_ts) VALUES (?,?,datetime('now'))"
                    " ON CONFLICT(metric) DO UPDATE SET state=excluded.state, updated_ts=excluded.updated_ts",
                    (e.name, e.state.value),
                )

    def _save_sample(self, snapshot: GateSnapshot, window: WindowMetrics) -> None:
        """Persistiert die echten Fensterkennzahlen (nicht nur die Threshold-Metriken)."""
        with self._conn() as c:
            c.execute(
                "INSERT INTO metric_samples (ts, n, retrieval_similarity, cutoff_hit_rate, groundedness,"
                " refusal_rate, error_rate, answered_rate, mean_latency_ms, gate_state)"
                " VALUES (datetime('now'),?,?,?,?,?,?,?,?,?)",
                (
                    window.n,
                    window.retrieval_similarity,
                    window.cutoff_hit_rate,
                    window.groundedness,
                    window.refusal_rate,
                    window.error_rate,
                    window.answered_rate,
                    window.mean_latency_ms,
                    snapshot.state.value,
                ),
            )

    def evaluate(self, update_gate: bool = True) -> GateSnapshot:
        records = self._load_window(self.thresholds.window.size)
        snapshot = evaluate_records(
            records, self.thresholds, prev_states=self._prev_states(),
            window_size=self.thresholds.window.size,
        )
        window = compute_window_metrics(records, cutoff=self.thresholds.relevance.cutoff)
        self._save_states(snapshot.metrics)
        self._save_sample(snapshot, window)
        if update_gate:
            gate_bridge.write_gate_state(snapshot, path=self.gate_path, key_path=self.key_path)
        return snapshot
