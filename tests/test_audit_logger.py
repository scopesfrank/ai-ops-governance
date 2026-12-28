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


def test_corrupt_line_reports_ok_false(tmp_path):
    path = tmp_path / "audit.jsonl"
    log = AuditLogger(path)
    log.append("retrieval", "system", {"query": "q1"})
    log.append("gate_change", "monitoring", {"to": "OPEN"})

    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text(lines[0] + "\n" + lines[1][:20], encoding="utf-8")

    res = AuditLogger(path).verify()
    assert res["ok"] is False
    assert res["broken_at"] == 2
    assert "corrupt" in res["reason"]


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


def test_missing_log_file_fails_closed(tmp_path):
    path = tmp_path / "does_not_exist.jsonl"
    res = AuditLogger(path).verify()
    assert res["ok"] is False
    assert res["entries"] == 0
    assert "fehlt" in res["reason"]
    assert str(path) in res["reason"]


def test_cli_audit_verify_missing_file_exit_1(tmp_path):
    from typer.testing import CliRunner

    import cli

    missing = tmp_path / "does_not_exist.jsonl"
    result = CliRunner().invoke(cli.app, ["audit", "verify", "--path", str(missing)])
    assert result.exit_code == 1
    assert json.loads(result.stdout.strip())["ok"] is False


def test_cli_audit_verify_valid_log_exit_0(tmp_path):
    from typer.testing import CliRunner

    import cli

    path = tmp_path / "audit.jsonl"
    AuditLogger(path).append("retrieval", "system", {"query": "q1"})
    result = CliRunner().invoke(cli.app, ["audit", "verify", "--path", str(path)])
    assert result.exit_code == 0
    assert json.loads(result.stdout.strip())["ok"] is True