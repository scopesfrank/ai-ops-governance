"""Art. 14 EU AI Act - menschliche Aufsicht (Freigabe / Override).

CLI-basierte Schritte mit *Pflichtbegruendung*, *Operator-ID* und
*unveraenderlichem* Audit-Eintrag:
- ``approve``   : Freigabe einer Aktion/Version
- ``reject``    : Ablehnung
- ``reset-gate``: begruendeter Gate-Reset (nach Behebung) - setzt den
  Hermes-Gate-Contract auf ``OPEN`` und protokolliert Operator + Begruendung.

Fuer die Kommandozeile siehe ``cli.py``; die Funktionen hier sind auch direkt
importierbar (z. B. aus der Incident-Simulation).
"""
from __future__ import annotations

from pathlib import Path

from compliance.audit_logger import AuditLogger
from core.models import GateSnapshot, GateState, utcnow
from monitoring import gate_bridge

MIN_REASON_LEN = 8


def _require(reason: str, operator: str) -> None:
    if not reason or len(reason.strip()) < MIN_REASON_LEN:
        raise ValueError(f"Begruendung ist Pflicht (>= {MIN_REASON_LEN} Zeichen)")
    if not operator or not operator.strip():
        raise ValueError("Operator-ID ist Pflicht")


def approve(target: str, reason: str, operator: str, logger: AuditLogger | None = None) -> dict:
    _require(reason, operator)
    logger = logger or AuditLogger()
    entry = logger.append(
        "human_override", operator,
        {"decision": "approve", "target": target, "reason": reason},
    )
    return {"decision": "approve", "target": target, "operator": operator, "audit_seq": entry["seq"]}


def reject(target: str, reason: str, operator: str, logger: AuditLogger | None = None) -> dict:
    _require(reason, operator)
    logger = logger or AuditLogger()
    entry = logger.append(
        "human_override", operator,
        {"decision": "reject", "target": target, "reason": reason},
    )
    return {"decision": "reject", "target": target, "operator": operator, "audit_seq": entry["seq"]}


def reset_gate(
    reason: str,
    operator: str,
    gate_path: str | Path | None = None,
    key_path: str | Path | None = None,
    logger: AuditLogger | None = None,
    window_size: int = 0,
) -> dict:
    """Setzt das Gate begruendet auf OPEN und protokolliert den Eingriff.

    Hinweis: Ein Reset ist eine *menschliche* Entscheidung. Es ist kein
    automatischer Fix - die Ursache muss zuvor behoben sein (siehe Runbook).
    """
    _require(reason, operator)
    logger = logger or AuditLogger()
    snapshot = GateSnapshot(
        state=GateState.OPEN,
        action_authorized=True,
        hard_block=False,
        reason=f"MENSCHLICHER GATE-RESET durch {operator}: {reason}",
        metrics=[],
        window_size=window_size,
        window_n=0,
        updated_at_utc=utcnow(),
    )
    record = gate_bridge.write_gate_state(snapshot, path=gate_path, key_path=key_path)
    entry = logger.append(
        "gate_change", operator,
        {"change": "reset_gate", "to": "OPEN", "reason": reason,
         "gate_state_sequence": record["sequence"]},
    )
    return {"decision": "reset-gate", "operator": operator, "gate_state": record,
            "audit_seq": entry["seq"]}
