from __future__ import annotations

import sys
import types

from core.models import AnswerStatus
from monitoring import rag_adapter
from monitoring.rag_adapter import MockBackend, SiblingRepoBackend, get_backend


def test_mock_backend_query_and_record():
    backend = MockBackend()
    res = backend.query("Wie viel RAM hat der Server SRV-01?", ["all"])
    assert res["status"] == "ANSWERED"
    assert res["chunk_ids"], "MockBackend muss Chunk-IDs liefern"
    assert all(isinstance(cid, str) for cid in res["chunk_ids"])

    rec = backend.record("Wie viel RAM hat der Server SRV-01?", ["all"], latency_ms=12.5)
    assert rec.status == AnswerStatus.ANSWERED
    assert rec.chunk_ids == res["chunk_ids"]
    assert rec.latency_ms == 12.5


def test_get_backend_unknown_name_raises():
    try:
        get_backend("gibt-es-nicht")
    except ValueError as exc:
        assert "unbekanntes Backend" in str(exc)
    else:
        raise AssertionError("ValueError erwartet")


class _HitObj:
    def __init__(self, score, chunk_id=None, id_=None):
        self.score = score
        if chunk_id is not None:
            self.chunk_id = chunk_id
        if id_ is not None:
            self.id = id_


class _FakeStore:
    def __init__(self, hits):
        self.hits = hits

    def retrieve_secure(self, query, groups, top_k=3, audit_user="anonymous"):
        return self.hits


def _sibling_backend(tmp_path, monkeypatch, hits):
    monkeypatch.setattr(rag_adapter, "SIBLING_REPO", tmp_path)
    (tmp_path / "store.py").write_text("# dummy\n", encoding="utf-8")
    backend = SiblingRepoBackend()
    backend._store = _FakeStore(hits)

    fake_generate = types.ModuleType("generate")
    fake_generate.generate_grounded_answer = lambda query, hits: {
        "status": "ANSWERED",
        "answer": "SRV-01 hat 64 GB RAM.",
        "sources": ["netzwerk_technik.md"],
        "grounded": True,
    }
    monkeypatch.setitem(sys.modules, "generate", fake_generate)
    return backend


def test_sibling_backend_derives_chunk_ids_from_hits(tmp_path, monkeypatch):
    hits = [
        _HitObj(0.91, chunk_id="netzwerk_technik.md::0"),
        {"id": "backup_konzept.md::2", "score": 0.80},
        {"chunk_id": "it_sicherheitsrichtlinie.md::1", "score": 0.72},
        _HitObj(0.5),  # ohne ID -> wird uebersprungen
    ]
    backend = _sibling_backend(tmp_path, monkeypatch, hits)

    res = backend.query("Wie viel RAM hat der Server SRV-01?", ["all"], top_k=4)
    assert res["chunk_ids"] == [
        "netzwerk_technik.md::0",
        "backup_konzept.md::2",
        "it_sicherheitsrichtlinie.md::1",
    ]
    assert res["scores"] == [0.91, 0.8, 0.72, 0.5]

    rec = backend.record("Wie viel RAM hat der Server SRV-01?", ["all"], top_k=4)
    assert rec.status == AnswerStatus.ANSWERED
    assert rec.chunk_ids == res["chunk_ids"]
    assert rec.grounded is True


def test_sibling_backend_handles_empty_hits(tmp_path, monkeypatch):
    backend = _sibling_backend(tmp_path, monkeypatch, [])
    res = backend.query("beliebige Frage", ["all"])
    assert res["chunk_ids"] == []
    assert res["scores"] == []
