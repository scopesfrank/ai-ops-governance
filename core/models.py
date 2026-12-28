"""Pydantic-v2-Datenmodelle (Contracts) fuer ai-ops-governance.

Kompatibilitaet:
- Retrieval-/Antwort-Strukturen folgen ``local-rag-rbac`` (``store.Hit`` /
  ``generate.generate_grounded_answer``).
- Die Gate-Zustaende folgen der ``BASELINE/OPEN/CLOSED/ERROR``-Disziplin aus
  ``hermes-governance-framework``; ``DEGRADED`` kommt als Warnstufe hinzu.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, model_validator


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AnswerStatus(str, Enum):
    ANSWERED = "ANSWERED"
    BLOCKED_NO_EVIDENCE = "BLOCKED_NO_EVIDENCE"
    RBAC = "RBAC"
    ERROR = "ERROR"


class GateState(str, Enum):
    BASELINE = "BASELINE"
    OPEN = "OPEN"
    DEGRADED = "DEGRADED"
    CLOSED = "CLOSED"
    ERROR = "ERROR"


# Severity-Ordnung der "echten" Gate-Zustaende (hoeher = schlechter).
# BASELINE/ERROR werden separat behandelt und nicht in die Worst-of-
# Sortierung gemischt.
STATE_SEVERITY: dict[GateState, int] = {
    GateState.OPEN: 0,
    GateState.DEGRADED: 1,
    GateState.CLOSED: 2,
}


def worst_state(states: list[GateState]) -> GateState:
    """Schlechtester Zustand einer Liste; BASELINE, wenn nichts bewertbar."""
    real = [s for s in states if s in STATE_SEVERITY]
    if not real:
        return GateState.BASELINE
    return max(real, key=lambda s: STATE_SEVERITY[s])


class RetrievalRecord(BaseModel):
    """Eine beobachtete RAG-Anfrage (Eingang des Monitorings).

    ``scores`` sind die Top-k-Cosine-Similarities der abgerufenen Chunks,
    ``chunk_ids`` die stabilen Chunk-Bezeichner (fuer Audit/Reproduktion).
    """

    query: str
    user: str = "anonymous"
    groups: list[str] = Field(default_factory=lambda: ["all"])
    status: AnswerStatus
    scores: list[float] = Field(default_factory=list)
    grounded: bool = True
    sources: list[str] = Field(default_factory=list)
    chunk_ids: list[str] = Field(default_factory=list)
    latency_ms: float = 0.0
    ts: datetime = Field(default_factory=utcnow)

    @property
    def is_answered(self) -> bool:
        return self.status == AnswerStatus.ANSWERED

    @property
    def is_refusal(self) -> bool:
        return self.status == AnswerStatus.BLOCKED_NO_EVIDENCE

    @property
    def top_score(self) -> float:
        return max(self.scores) if self.scores else 0.0

    @property
    def mean_score(self) -> float:
        return sum(self.scores) / len(self.scores) if self.scores else 0.0


class MetricThreshold(BaseModel):
    """Warn-/Kritisch-Schwellen einer Metrik, inkl. optionaler Untergrenze.

    ``direction`` sagt, welche Richtung *schlechter* ist:
    - ``below`` : niedrige Werte sind schlecht (z. B. Similarity, Groundedness)
    - ``above`` : hohe Werte sind schlecht (z. B. Ablehnungsrate steigt)
    ``warn_low``/``critical_low`` erfassen zusaetzlich die Gegenrichtung
    (z. B. unerwarteter *Abfall* der Ablehnungsrate -> Halluzinationsrisiko).
    """

    warn: float
    critical: float
    direction: Literal["below", "above"] = "below"
    warn_low: float | None = None
    critical_low: float | None = None

    @model_validator(mode="after")
    def _check_ordering(self) -> "MetricThreshold":
        """Erzwingt eine Ordnung, die zur Bewertungsrichtung passt.

        Sonst wuerde eine vertauschte Schwelle still laden und die
        Zustandslogik des Gates invertieren.
        """
        if self.direction == "below":
            # niedrig = schlechter -> critical muss unter warn liegen
            if self.critical >= self.warn:
                raise ValueError(
                    f"direction=below verlangt critical < warn (warn={self.warn}, critical={self.critical})"
                )
        else:
            # hoch = schlechter -> warn muss unter critical liegen
            if self.warn >= self.critical:
                raise ValueError(
                    f"direction=above verlangt warn < critical (warn={self.warn}, critical={self.critical})"
                )
        # Untergrenze (Gegenrichtung): nur aktiv, wenn beide > 0 gesetzt sind
        # (0.0 = Default "keine Untergrenze" laut thresholds.yaml).
        if (
            self.warn_low is not None
            and self.critical_low is not None
            and self.warn_low > 0.0
            and self.critical_low > 0.0
            and self.critical_low >= self.warn_low
        ):
            raise ValueError(
                "Untergrenze verlangt critical_low < warn_low "
                f"(warn_low={self.warn_low}, critical_low={self.critical_low})"
            )
        return self


class WindowMetrics(BaseModel):
    """Aggregierte Kennzahlen eines rollierenden Fensters."""

    n: int
    retrieval_similarity: float
    cutoff_hit_rate: float
    groundedness: float
    refusal_rate: float
    error_rate: float = 0.0
    answered_rate: float
    mean_latency_ms: float
    as_of: datetime = Field(default_factory=utcnow)


class MetricEvaluation(BaseModel):
    name: str
    value: float
    state: GateState
    reason: str
    warn: float
    critical: float
    direction: str


class GateSnapshot(BaseModel):
    """Zustand des Drift-Gates zu einem Bewertungszeitpunkt (Modul 1)."""

    gate: str = "rag-drift"
    state: GateState
    action_authorized: bool
    hard_block: bool
    reason: str
    metrics: list[MetricEvaluation] = Field(default_factory=list)
    window_size: int = 0
    window_n: int = 0
    sequence: int = 0
    prev_hash: str = ""
    updated_at_utc: datetime = Field(default_factory=utcnow)
