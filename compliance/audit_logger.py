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


def _parse_jsonl(text: str) -> tuple[list[dict[str, Any]], int | None, str | None]:
    """Parst JSONL tolerant: liefert (entries, gebrochene_zeile, grund).

    Eine abgeschnittene oder korrupte Zeile bricht nicht ab, sondern wird als
    ``(entries_bis_dahin, zeilennummer, grund)`` gemeldet, damit ``verify()``
    formal ``ok=false`` liefern kann.
    """
    entries: list[dict[str, Any]] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError as exc:
            return entries, line_no, f"corrupt JSON at line {line_no}: {exc.msg}"
        if not isinstance(parsed, dict):
            return entries, line_no, f"corrupt JSON at line {line_no}: expected object"
        entries.append(parsed)
    return entries, None, None


def read_entries(path: str | Path | None = None) -> list[dict[str, Any]]:
    p = Path(path or DEFAULT_PATH)
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


class AuditLogger:
    """Schreibt und verifiziert das append-only, hash-verkettete Audit-Log."""

    def __init__(self, path: str | Path | None = None, anchor_path: str | Path | None = None) -> None:
        self.path = Path(path or DEFAULT_PATH)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Externer Anker: verankert Sequenznummer + Hash des letzten Eintrags,
        # damit auch ein *gekuerztes oder geleertes* Log erkannt wird.
        self.anchor_path = Path(anchor_path) if anchor_path else self.path.with_name(self.path.name + ".anchor")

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
        self._write_anchor(entry)
        return entry

    def _write_anchor(self, entry: dict[str, Any]) -> None:
        self.anchor_path.write_text(
            json.dumps({"seq": entry["seq"], "hash": entry["hash"]}), encoding="utf-8"
        )

    def verify(self) -> dict[str, Any]:
        """Prueft Anker und Hash-Kette; liefert ok/entries/broken_at."""
        if not self.path.exists():
            return {"ok": False, "entries": 0, "broken_at": None,
                    "reason": f"Audit-Log-Datei fehlt: {self.path}"}
        try:
            text = self.path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            return {"ok": False, "entries": 0, "broken_at": None,
                    "reason": f"Audit-Log nicht lesbar: {exc}"}
        entries, broken_line, parse_reason = _parse_jsonl(text)
        if broken_line is not None:
            return {"ok": False, "entries": len(entries), "broken_at": broken_line,
                    "reason": parse_reason}
        anchor = None
        if self.anchor_path.exists():
            try:
                anchor = json.loads(self.anchor_path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                anchor = None
        if anchor is not None:
            if not entries:
                return {"ok": False, "entries": 0, "broken_at": None,
                        "reason": "Log leer, aber Anker vorhanden (Suffix entfernt/geleert)"}
            last = entries[-1]
            if int(last.get("seq", 0)) != int(anchor.get("seq", -1)) or last.get("hash") != anchor.get("hash"):
                return {"ok": False, "entries": len(entries), "broken_at": last.get("seq"),
                        "reason": "Anker stimmt nicht mit letztem Eintrag ueberein (Kuerzung/Manipulation)"}

        prev_hash = GENESIS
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
