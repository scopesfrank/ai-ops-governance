"""RAG-Adapter: einheitliche Grenze zur lokalen RAG-Pipeline (local-rag-rbac).

Zwei Backends:
- ``MockBackend`` (Default): deterministische Fixtures (``core.mock_rag``) -
  laeuft ohne Ollama/Qdrant, geeignet fuer Tests, Eval und Simulation.
- ``SiblingRepoBackend``: importiert ``store``/``generate`` aus dem benachbarten
  ``local-rag-rbac``-Repo, falls dessen Dependencies (ollama, qdrant-client)
  verfuegbar sind. Bleibt sonst deaktiviert (kein stiller Fallback).
"""
from __future__ import annotations

import sys
from pathlib import Path

from core.config import ROOT
from core.mock_rag import MIN_SCORE, MockRag
from core.models import AnswerStatus, RetrievalRecord, utcnow

SIBLING_REPO = ROOT.parent / "local-rag-rbac"


def _hit_chunk_id(hit) -> str | None:
    """Chunk-ID eines Retrieval-Hits robust lesen (Objekt oder dict).

    Unterstuetzt ``hit.chunk_id``/``hit.id`` sowie ``chunk_id``/``id`` in
    dictfoermigen Hits; fehlende Werte werden uebersprungen.
    """
    if isinstance(hit, dict):
        value = hit.get("chunk_id", hit.get("id"))
    else:
        value = getattr(hit, "chunk_id", None)
        if value is None:
            value = getattr(hit, "id", None)
    return None if value is None else str(value)


def _hit_score(hit) -> float:
    """Score eines Retrieval-Hits robust lesen (Objekt oder dict)."""
    if isinstance(hit, dict):
        value = hit.get("score", 0.0)
    else:
        value = getattr(hit, "score", 0.0)
    return round(float(value or 0.0), 4)


class MockBackend:
    """Deterministisches Backend (Fixtures) - Default fuer lokale Laeufe."""

    name = "mock"

    def __init__(self, cutoff: float = MIN_SCORE):
        self.rag = MockRag(cutoff=cutoff)
        self.cutoff = cutoff

    def query(self, query: str, groups: list[str], user: str = "anonymous", top_k: int = 3) -> dict:
        return self.rag.answer(query, groups, top_k=top_k)

    def record(self, query: str, groups: list[str], user: str = "anonymous", top_k: int = 3,
               latency_ms: float = 0.0) -> RetrievalRecord:
        res = self.query(query, groups, user=user, top_k=top_k)
        return RetrievalRecord(
            query=query, user=user, groups=list(groups),
            status=AnswerStatus(res["status"]),
            scores=res["scores"], grounded=bool(res["grounded"]),
            sources=res["sources"], chunk_ids=res["chunk_ids"],
            latency_ms=latency_ms, ts=utcnow(),
        )


class SiblingRepoBackend:
    """Backend gegen die echte local-rag-rbac-Pipeline (optional).

    Erfordert einen indizierten ``Store`` (Ollama-Embeddings + Qdrant). Wird
    nicht automatisch aktiviert; ein fehlendes Ollama/Qdrant wirft einen
    klaren Fehler statt still auf Fixtures zurueckzufallen.
    """

    name = "local-rag-rbac"

    def __init__(self, qdrant_url: str | None = None):
        if not (SIBLING_REPO / "store.py").exists():
            raise RuntimeError(f"local-rag-rbac nicht gefunden: {SIBLING_REPO}")
        if str(SIBLING_REPO) not in sys.path:
            sys.path.insert(0, str(SIBLING_REPO))
        self._store = None
        self._qdrant_url = qdrant_url

    def _ensure_store(self):
        if self._store is None:
            from store import Store  # type: ignore  # aus SIBLING_REPO

            self._store = Store(qdrant_url=self._qdrant_url)
        return self._store

    def query(self, query: str, groups: list[str], user: str = "anonymous", top_k: int = 3) -> dict:
        store = self._ensure_store()
        from generate import generate_grounded_answer  # type: ignore

        hits = store.retrieve_secure(query, groups, top_k=top_k, audit_user=user)
        result = generate_grounded_answer(query, hits)
        return {
            "status": result["status"],
            "answer": result["answer"],
            "scores": [_hit_score(h) for h in hits],
            "sources": result.get("sources", []),
            "chunk_ids": [cid for cid in (_hit_chunk_id(h) for h in hits) if cid is not None],
            "grounded": result.get("grounded", True),
        }

    def record(self, query: str, groups: list[str], user: str = "anonymous", top_k: int = 3,
               latency_ms: float = 0.0) -> RetrievalRecord:
        res = self.query(query, groups, user=user, top_k=top_k)
        return RetrievalRecord(
            query=query, user=user, groups=list(groups),
            status=AnswerStatus(res["status"]),
            scores=res["scores"], grounded=bool(res["grounded"]),
            sources=res["sources"], chunk_ids=res["chunk_ids"],
            latency_ms=latency_ms, ts=utcnow(),
        )


def get_backend(name: str = "mock", **kwargs):
    if name == "mock":
        return MockBackend(**kwargs)
    if name in ("local-rag-rbac", "sibling"):
        return SiblingRepoBackend(**kwargs)
    raise ValueError(f"unbekanntes Backend: {name!r} (erwartet: mock | local-rag-rbac)")
