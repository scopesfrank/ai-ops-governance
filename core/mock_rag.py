"""Deterministischer RAG-Mock (Fixtures) - Schnittstelle zu local-rag-rbac.

Ersetzt die echten LLM-/Embedding-Aufrufe durch eine reproduzierbare,
lokale Retrieval+Extraktion. Gleiche Rueckgabeform wie ``local-rag-rbac``:
``status`` (ANSWERED / BLOCKED_NO_EVIDENCE), ``scores`` (Top-k-Similarities),
``sources``, ``chunk_ids``. Kein Netzwerk, keine paid API, kein Ollama.

Der Mock dient Eval-Suite, Tests und der Incident-Simulation als stabile,
deterministische Datenquelle. Fuer einen echten Lauf siehe
``monitoring.rag_adapter.SiblingRepoBackend``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

MIN_SCORE = 0.45  # Fail-closed-Schwelle (identisch zu local-rag-rbac generate.py)

_STOPWORDS = frozenset(
    {
        "wie", "ist", "der", "die", "das", "des", "dem", "den", "und", "hat",
        "haben", "wer", "was", "welche", "welches", "welcher", "um", "viel",
        "uhr", "muss", "muessen", "nutzt", "laeuft", "gilt", "gibt", "wann",
        "im", "in", "auf", "von", "fuer", "mit", "bei", "aus", "ein", "eine",
        "sind", "laut", "lautet", "aktuelle", "aktuelle", "hoch",
    }
)

_TOKEN_RE = re.compile(r"[a-z0-9\u00e4\u00f6\u00fc\u00df]+")


def tokenize(text: str) -> list[str]:
    """Kleinschreibung + Wortzerlegung; Stoppwoerter werden entfernt."""
    return [t for t in _TOKEN_RE.findall(text.lower()) if t not in _STOPWORDS]


@dataclass(frozen=True)
class Doc:
    chunk_id: str
    source: str
    text: str
    access_group: str
    acl: list[str]
    keywords: frozenset[str]


def _kw(*words: str) -> frozenset[str]:
    return frozenset(w.lower() for w in words)


CORPUS: list[Doc] = [
    Doc(
        chunk_id="c-netz-1",
        source="netzwerk_technik.md",
        text="Der Server SRV-01 hat 64 GB RAM. Das interne LAN nutzt das Subnetz 10.0.0.0/24.",
        access_group="all",
        acl=["all"],
        keywords=_kw("server", "srv", "srv-01", "01", "ram", "64", "interne", "lan", "subnetz", "10.0.0.0/24", "netzwerk"),
    ),
    Doc(
        chunk_id="c-sich-1",
        source="it_sicherheitsrichtlinie.md",
        text="Passwoerter muessen mindestens 14 Zeichen haben. Multi-Faktor-Authentifizierung (MFA) ist verpflichtend.",
        access_group="all",
        acl=["all"],
        keywords=_kw("passwort", "passwoerter", "passwortlaenge", "mindestlaenge", "mindestens",
                     "zeichen", "14", "mfa", "multi", "faktor", "authentifizierung", "verpflichtend", "pflicht"),
    ),
    Doc(
        chunk_id="c-back-1",
        source="backup_konzept.md",
        text="Das taegliche Backup laeuft um 02:00 Uhr und wird offsite gespiegelt.",
        access_group="all",
        acl=["all"],
        keywords=_kw("backup", "taegliche", "taeglich", "02:00", "konzept", "offsite", "spiegelt"),
    ),
    Doc(
        chunk_id="c-betr-1",
        source="betriebshandbuch.md",
        text="Das Betriebshandbuch beschreibt die Betriebsprozesse und Eskalationswege.",
        access_group="all",
        acl=["all"],
        keywords=_kw("betriebshandbuch", "betriebsprozesse", "eskalation"),
    ),
    Doc(
        chunk_id="c-hr-1",
        source="hr_gehaltsrichtlinie.md",
        text="Das durchschnittliche Gehalt der IT betraegt 5200 EUR brutto.",
        access_group="hr_confidential",
        acl=["hr_confidential"],
        keywords=_kw("gehalt", "gehaltsrichtlinie", "durchschnittliche", "it", "5200", "eur"),
    ),
    Doc(
        chunk_id="c-comp-1",
        source="compliance_notiz.md",
        text="Management-Notiz: Die Compliance-Freigabe erfolgt quartalsweise.",
        access_group="management",
        acl=["management"],
        keywords=_kw("compliance", "management", "freigabe", "quartalsweise"),
    ),
]


class MockRag:
    """Deterministische Retrieval + extraktive Antwort ueber ``CORPUS``."""

    def __init__(self, corpus: list[Doc] | None = None, cutoff: float = MIN_SCORE):
        self.corpus = list(corpus if corpus is not None else CORPUS)
        self.cutoff = cutoff

    @staticmethod
    def _token_matches(tok: str, kws: frozenset[str]) -> bool:
        if tok in kws:
            return True
        if len(tok) >= 4:
            for k in kws:
                if len(k) >= 4 and (k.startswith(tok) or tok.startswith(k)):
                    return True
        return False

    def score_doc(self, tokens: list[str], doc: Doc) -> float:
        if not tokens:
            return 0.0
        matched = sum(1 for t in tokens if self._token_matches(t, doc.keywords))
        return matched / len(tokens)

    def retrieve(self, query: str, groups: list[str], top_k: int = 3) -> list[tuple[Doc, float]]:
        tokens = tokenize(query)
        allowed = set(groups) | {"all"}
        scored: list[tuple[Doc, float]] = []
        for doc in self.corpus:
            if not (set(doc.acl) & allowed):
                continue  # RBAC-Pre-Filter: nicht freigegebene Chunks nie sehen
            s = self.score_doc(tokens, doc)
            if s > 0.0:
                scored.append((doc, s))
        scored.sort(key=lambda x: (-x[1], x[0].chunk_id))
        return scored[:top_k]

    def answer(self, query: str, groups: list[str], top_k: int = 3) -> dict:
        hits = self.retrieve(query, groups, top_k=top_k)
        relevant = [(d, s) for d, s in hits if s >= self.cutoff]
        if not relevant:
            return {
                "status": "BLOCKED_NO_EVIDENCE",
                "answer": "Nicht durch vorliegende Dokumente belegt.",
                "scores": [round(s, 4) for _, s in hits],
                "sources": [],
                "chunk_ids": [],
                "grounded": True,
            }
        sources = sorted({d.source for d, _ in relevant})
        answer = " ".join(d.text for d, _ in relevant)
        return {
            "status": "ANSWERED",
            "answer": answer,
            "scores": [round(s, 4) for _, s in relevant],
            "sources": sources,
            "chunk_ids": [d.chunk_id for d, _ in relevant],
            "grounded": True,
        }
