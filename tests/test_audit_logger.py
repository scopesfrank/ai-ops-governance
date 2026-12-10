from __future__ import annotations

import json

import pytest

from compliance.audit_logger import AuditLogger


def test_chain_verify_ok(tmp_path):
    path = tmp_path / "audit.jsonl"
    log = AuditLogger(path)
    log.append("retrieval", "system", {"query": "q1"})
    log.append("gate_change", "monitoring", {"to": "CLOSED"})
    res = log.verify()
    assert res["ok"] is True
    assert res["entries"] == 2


def test_tamper_breaks_chain(tmp_path):
    path = tmp_path / "audit.jsonl"
    log = AuditLogger(path)
    log.append("retrieval", "system", {"query": "q1"})
    log.append("gate_change", "monitoring", {"to": "OPEN"})

    lines = path.read_text(encoding="utf-8").splitlines()
    first = json.loads(lines[0])
    first["payload"]["query"] = "MANIPULIERT"
    lines[0] = json.dumps(first, sort_keys=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    res = AuditLogger(path).verify()
    assert res["ok"] is False
    assert res["broken_at"] == 1


def test_unknown_event_type_rejected(tmp_path):
    log = AuditLogger(tmp_path / "a.jsonl")
    with pytest.raises(ValueError):
        log.append("does_not_exist", "x", {})


def test_truncation_detected_via_anchor(tmp_path):
    path = tmp_path / "audit.jsonl"
    log = AuditLogger(path)
    log.append("retrieval", "system", {"q": 1})
    log.append("gate_change", "monitoring", {"to": "OPEN"})
    assert log.verify()["ok"] is True

    # Suffix entfernen -> Anker passt nicht mehr
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text(lines[0] + "\n", encoding="utf-8")
    assert log.verify()["ok"] is False

    # voellig leeren -> Anker vorhanden, Log leer
    path.write_text("", encoding="utf-8")
    assert log.verify()["ok"] is False