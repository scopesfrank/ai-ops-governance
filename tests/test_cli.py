from __future__ import annotations

import json

from typer.testing import CliRunner

import cli
from compliance.audit_logger import AuditLogger

runner = CliRunner()


def _invoke(*args: str):
    return runner.invoke(cli.app, list(args))


def test_cli_triage_valid_severity():
    res = _invoke("triage", "--severity", "SEV-2")
    assert res.exit_code == 0, res.output
    assert "severity=SEV-2" in res.output
    assert "Zeitpunkt des Vorfalls" in res.output


def test_cli_triage_invalid_severity_exits_2_without_traceback():
    res = _invoke("triage", "--severity", "SEV-9")
    assert res.exit_code == 2, res.output
    assert "unbekannter Schweregrad" in res.output
    assert "Traceback" not in res.output


def test_cli_audit_verify_ok_and_missing(tmp_path):
    audit = tmp_path / "audit.jsonl"
    AuditLogger(audit).append("gate_change", "tester", {"to": "OPEN", "reason": "test"})

    ok = _invoke("audit", "verify", "--path", str(audit))
    assert ok.exit_code == 0, ok.output
    payload = json.loads(ok.output.strip().splitlines()[-1])
    assert payload["ok"] is True
    assert payload["entries"] == 1

    missing = _invoke("audit", "verify", "--path", str(tmp_path / "fehlt.jsonl"))
    assert missing.exit_code == 1
    assert json.loads(missing.output.strip().splitlines()[-1])["ok"] is False


def test_cli_gate_check_missing_state_exits_2(tmp_path):
    res = _invoke("gate", "check", "--path", str(tmp_path / "gate_state.json"),
                  "--key", str(tmp_path / "gate.key"))
    assert res.exit_code == 2, res.output
    assert "GATE=ERROR" in res.output
    assert "Traceback" not in res.output


def test_cli_docs_build_writes_tmp_file(tmp_path):
    target = tmp_path / "annex.md"
    res = _invoke("docs", "build", "--out", str(target))
    assert res.exit_code == 0, res.output
    assert target.exists()
    assert "DOC=" in res.output


def test_cli_docs_build_value_error_exits_2(tmp_path, monkeypatch):
    from compliance.docs_gen import build_tech_doc

    def _boom(**kwargs):
        raise ValueError("kaputte Konfiguration")

    monkeypatch.setattr(build_tech_doc, "build", _boom)
    res = _invoke("docs", "build", "--out", str(tmp_path / "annex.md"))
    assert res.exit_code == 2, res.output
    assert "kaputte Konfiguration" in res.output
    assert "Traceback" not in res.output


def test_cli_eval_happy_path():
    res = _invoke("eval")
    assert res.exit_code == 0, res.output
    assert "EVAL=PASS" in res.output
