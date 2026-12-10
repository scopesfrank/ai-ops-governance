from __future__ import annotations

import pytest

from compliance.audit_logger import AuditLogger
from compliance.human_oversight import approve, reject, reset_gate
from core.models import GateState
from monitoring import gate_bridge


def test_require_reason_and_operator(tmp_path):
    log = AuditLogger(tmp_path / "a.jsonl")
    with pytest.raises(ValueError):
        approve("v1", "kurz", "operator:frank", logger=log)  # < 8 Zeichen
    with pytest.raises(ValueError):
        reject("v1", "Begruendung lang genug", "", logger=log)  # Operator fehlt


def test_approve_logs(tmp_path):
    log = AuditLogger(tmp_path / "a.jsonl")
    res = approve("model-1", "Freigabe nach Review", "operator:frank", logger=log)
    assert res["decision"] == "approve"
    assert log.verify()["ok"]


def test_reset_gate_sets_open_and_audits(tmp_path):
    gate = tmp_path / "gate_state.json"
    key = tmp_path / "gate.key"
    log = AuditLogger(tmp_path / "a.jsonl")

    res = reset_gate("Ursache behoben, Eval gruen", "operator:frank",
                     gate_path=gate, key_path=key, logger=log)
    assert res["gate_state"]["state"] == GateState.OPEN.value

    stored = gate_bridge.read_gate_state(gate)
    key_bytes = gate_bridge.load_or_create_key(key)
    assert gate_bridge.verify_contract(stored, key_bytes)
    assert stored["state"] == "OPEN"
    assert log.verify()["ok"]