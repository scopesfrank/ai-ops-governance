"""Hermes-Gate-Contract: Export des Drift-Gate-Zustands fuer die Orchestrierung.

Contract-Format folgt der ``BASELINE/OPEN/CLOSED/ERROR``-Disziplin aus
``hermes-governance-framework`` und erweitert sie um ``DEGRADED`` (Warnstufe).

``runtime/gate_state.json`` ist HMAC-SHA256-signiert und hash-verkettet
(``prev_hash`` -> ``hash``). Hermes blockiert bei ``CLOSED`` (und fail-closed
bei ``ERROR``) und leitet bei ``DEGRADED`` auf einen sicheren Fallback.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from core.config import RUNTIME_DIR
from core.hashing import canonical_sha256, hmac_sign, hmac_verify, load_or_create_key
from core.models import GateSnapshot, GateState

DEFAULT_GATE_PATH = RUNTIME_DIR / "gate_state.json"
DEFAULT_KEY_PATH = RUNTIME_DIR / "gate.key"

CONTRACT_NAME = "hermes-governance/gate-state"
CONTRACT_VERSION = "1.0"


class GateStateContract(BaseModel):
    contract: str = CONTRACT_NAME
    version: str = CONTRACT_VERSION
    gate: str
    state: GateState
    action_authorized: bool
    hard_block: bool
    reason: str
    metrics: list[dict[str, Any]] = Field(default_factory=list)
    window_size: int = 0
    window_n: int = 0
    sequence: int = 0
    prev_hash: str = ""
    updated_at_utc: str = ""
    signature: str = ""
    hash: str = ""


def _base_fields(contract: dict[str, Any]) -> dict[str, Any]:
    """Signaturbasis: alle Felder ausser ``signature`` und ``hash``."""
    return {k: v for k, v in contract.items() if k not in ("signature", "hash")}


def build_contract(snapshot: GateSnapshot, prev: dict[str, Any] | None, key: bytes) -> dict[str, Any]:
    sequence = (int(prev.get("sequence", 0)) + 1) if prev else 1
    prev_hash = str(prev.get("hash", "")) if prev else ""
    base = {
        "contract": CONTRACT_NAME,
        "version": CONTRACT_VERSION,
        "gate": snapshot.gate,
        "state": snapshot.state.value,
        "action_authorized": snapshot.action_authorized,
        "hard_block": snapshot.hard_block,
        "reason": snapshot.reason,
        "metrics": [m.model_dump(mode="json") for m in snapshot.metrics],
        "window_size": snapshot.window_size,
        "window_n": snapshot.window_n,
        "sequence": sequence,
        "prev_hash": prev_hash,
        "updated_at_utc": snapshot.updated_at_utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    signature = hmac_sign(base, key)
    record = {**base, "signature": signature}
    record["hash"] = canonical_sha256(record)
    return record


def verify_contract(record: dict[str, Any], key: bytes) -> bool:
    sig = record.get("signature", "")
    if not hmac_verify(_base_fields(record), sig, key):
        return False
    expected = canonical_sha256({**_base_fields(record), "signature": sig})
    return expected == record.get("hash", "")


def write_gate_state(
    snapshot: GateSnapshot,
    path: str | Path | None = None,
    key_path: str | Path | None = None,
    history_path: str | Path | None = None,
) -> dict[str, Any]:
    """Schreibt den signierten Gate-Contract atomar (tmp -> os.replace).

    Zusaetzlich wird jeder Contract an eine dauerhafte Historie
    (``gate_history.jsonl`` neben der Contract-Datei) angehaengt, sodass die
    Hash-Kette *rueckwirkend* pruefbar ist (nicht nur der letzte Stand).
    """
    p = Path(path or DEFAULT_GATE_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    key = load_or_create_key(key_path or DEFAULT_KEY_PATH)
    prev = read_gate_state(p) if p.exists() else None
    record = build_contract(snapshot, prev, key)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)

    hp = Path(history_path) if history_path else p.with_name("gate_history.jsonl")
    hp.parent.mkdir(parents=True, exist_ok=True)
    with hp.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    return record


def read_gate_state(path: str | Path | None = None) -> dict[str, Any]:
    p = Path(path or DEFAULT_GATE_PATH)
    return json.loads(p.read_text(encoding="utf-8"))


def _parse_jsonl(text: str) -> tuple[list[dict[str, Any]], int | None, str | None]:
    """Parst JSONL tolerant: liefert (records, gebrochene_zeile, grund)."""
    records: list[dict[str, Any]] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError as exc:
            return records, line_no, f"corrupt JSON at line {line_no}: {exc.msg}"
        if not isinstance(parsed, dict):
            return records, line_no, f"corrupt JSON at line {line_no}: expected object"
        records.append(parsed)
    return records, None, None


def verify_history(
    path: str | Path | None = None,
    key: bytes | None = None,
    key_path: str | Path | None = None,
    gate_path: str | Path | None = None,
) -> dict[str, Any]:
    """Prueft die *vollstaendige* Gate-Contract-Historie (Hash-Kette + Signaturen).

    Erkannt werden (jeweils ``ok=False``):
    - nicht lesbare Historie
    - korrupte/abgeschnittene JSON-Zeile (halb geschriebener Datensatz)
    - Datei endet nicht mit newline: der letzte Append wurde nicht
      abgeschlossen (Tail abgeschnitten). ``write_gate_state`` beendet jeden
      Datensatz mit ``\\n``, ein fehlendes newline ist daher ein Abbruchsignal.
    - Luecke in der ``sequence``-Folge (fehlende Zwischendatensaetze)
    - ``prev_hash``-Bruch oder ungueltige Signatur/Hash
    - fehlender letzter Contract: ``gate_state.json`` neben der Historie (oder
      ``gate_path``) hat eine hoehere Sequenz, als die Historie zuletzt
      enthaelt, bzw. bei gleicher Sequenz einen anderen Hash.
    """
    p = Path(path) if path else Path(DEFAULT_GATE_PATH).with_name("gate_history.jsonl")
    gp = Path(gate_path) if gate_path else p.with_name("gate_state.json")
    key_bytes = key or load_or_create_key(key_path or DEFAULT_KEY_PATH)
    if not p.exists():
        return {"ok": True, "records": 0, "broken_at": None, "reason": "no history"}
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return {"ok": False, "records": 0, "broken_at": None,
                "reason": f"history not readable: {exc}"}
    records, broken_line, parse_reason = _parse_jsonl(text)
    if broken_line is not None:
        return {"ok": False, "records": len(records), "broken_at": broken_line,
                "reason": parse_reason}
    if text and not text.endswith("\n"):
        last_line = len(text.splitlines())
        return {"ok": False, "records": len(records), "broken_at": last_line,
                "reason": f"history truncated: line {last_line} does not end with newline"}
    if not records:
        return {"ok": True, "records": 0, "broken_at": None}
    # Erster Datensatz ist die Wurzel der *verfolgten* Historie: sein prev_hash
    # darf auf einen frueheren (nicht mehr vorliegenden) Contract zeigen. Bei
    # einem frischen Verzeichnis ist er "" (echter Genesis). Ab da streng.
    prev = records[0].get("prev_hash", "")
    prev_seq: int | None = None
    for r in records:
        seq = r.get("sequence")
        if prev_seq is not None and seq != prev_seq + 1:
            return {"ok": False, "records": len(records), "broken_at": seq,
                    "reason": f"sequence gap: expected {prev_seq + 1}, got {seq}"}
        if r.get("prev_hash") != prev:
            return {"ok": False, "records": len(records), "broken_at": seq,
                    "reason": f"prev_hash mismatch at sequence {seq}"}
        if not verify_contract(r, key_bytes):
            return {"ok": False, "records": len(records), "broken_at": seq,
                    "reason": f"signature/hash invalid at sequence {seq}"}
        prev = r.get("hash", "")
        prev_seq = seq if isinstance(seq, int) else prev_seq
    # Abgleich mit dem aktuellen Contract: der letzte geschriebene Zustand muss
    # in der Historie angekommen sein.
    if gp.exists():
        try:
            current = read_gate_state(gp)
        except (OSError, json.JSONDecodeError) as exc:
            return {"ok": False, "records": len(records), "broken_at": None,
                    "reason": f"gate state not readable: {exc}"}
        cur_seq = current.get("sequence", 0)
        last = records[-1]
        last_seq = last.get("sequence", 0)
        if cur_seq > last_seq:
            return {"ok": False, "records": len(records), "broken_at": cur_seq,
                    "reason": f"missing contract in history: sequence {cur_seq} not recorded "
                              f"(history ends at sequence {last_seq})"}
        if cur_seq < last_seq:
            return {"ok": False, "records": len(records), "broken_at": last_seq,
                    "reason": f"gate state behind history: state sequence {cur_seq} < "
                              f"history sequence {last_seq}"}
        if current.get("hash") != last.get("hash"):
            return {"ok": False, "records": len(records), "broken_at": cur_seq,
                    "reason": f"history head hash differs from gate state at sequence {cur_seq}"}
    return {"ok": True, "records": len(records), "broken_at": None}


def hermes_should_block(state: str | GateState) -> bool:
    """Fail-closed: NUR ``OPEN`` autorisiert.

    ``CLOSED``, ``ERROR``, ``DEGRADED``, ``BASELINE`` und unbekannte Zustaende
    blockieren. Ein BASELINE-Contract (Bewertung ohne Daten) ist damit *nicht*
    freigegeben, sondern fail-closed.
    """
    val = state.value if isinstance(state, GateState) else str(state)
    return val != GateState.OPEN.value
