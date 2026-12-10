"""Art. 12 EU AI Act - automatische Protokollierung (Append-only, hash-verkettet).

Jeder Eintrag ist eine Zeile JSONL mit ``seq``, ``ts``, ``event_type``,
``actor``, ``payload``, ``prev_hash`` und ``hash``. ``hash`` =
sha256(prev_hash || canonical(entry ohne hash)). Die Kette ist ab dem ersten
Eintrag (``prev_hash`` = 64 Nullen = GENESIS) verifizierbar.

Erfasste Ereignisarten (events): retrieval, model_prompt, gate_change,
human_override, incident, pmm, deployment.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.config import RUNTIME_DIR
from core.hashing import chain_hash

DEFAULT_PATH = RUNTIME_DIR / "logs" / "audit.jsonl"
GENESIS = "0" * 64

KNOWN_EVENTS = (
    "retrieval", "model_prompt", "gate_change", "human_override",
    "incident", "pmm", "deployment",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_entries(path: str | Path | None = None) -> list[dict[str, Any]]:
    p = Path(path or DEFAULT_PATH)
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


class AuditLogger:
    """Schreibt und verifiziert das append-only, hash-verkettete Audit-Log."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path or DEFAULT_PATH)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _last(self) -> dict[str, Any] | None:
        entries = read_entries(self.path)
        return entries[-1] if entries else None

    def append(self, event_type: str, actor: str, payload: dict[str, Any]) -> dict[str, Any]:
        if event_type not in KNOWN_EVENTS:
            raise ValueError(f"unbekannter event_type: {event_type!r} (erwartet: {KNOWN_EVENTS})")
        prev = self._last()
        seq = (int(prev["seq"]) + 1) if prev else 1
        prev_hash = str(prev["hash"]) if prev else GENESIS
        entry = {
            "seq": seq,
            "ts": _now_iso(),
            "event_type": event_type,
            "actor": actor,
            "payload": payload,
            "prev_hash": prev_hash,
        }
        entry["hash"] = chain_hash(prev_hash, entry)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
        return entry

    def verify(self) -> dict[str, Any]:
        """Prueft die Hash-Kette; liefert ok/entries/broken_at."""
        prev_hash = GENESIS
        entries = read_entries(self.path)
        for e in entries:
            if e.get("prev_hash") != prev_hash:
                return {"ok": False, "entries": len(entries), "broken_at": e.get("seq"),
                        "reason": f"prev_hash mismatch at seq {e.get('seq')}"}
            expected = chain_hash(prev_hash, {k: v for k, v in e.items() if k != "hash"})
            if expected != e.get("hash"):
                return {"ok": False, "entries": len(entries), "broken_at": e.get("seq"),
                        "reason": f"hash mismatch at seq {e.get('seq')}"}
            prev_hash = e["hash"]
        return {"ok": True, "entries": len(entries), "broken_at": None}
