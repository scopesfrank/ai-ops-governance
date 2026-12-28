from __future__ import annotations

import sys
from pathlib import Path

import pytest

SIM_DIR = Path(__file__).resolve().parents[1] / "incidents" / "simulations" / "sim_001_drift_incident"
sys.path.insert(0, str(SIM_DIR))

import run_simulation  # noqa: E402


def test_simulation_end_to_end(tmp_path):
    summary = run_simulation.run(tmp_path / "out", apply_golden=False)
    assert summary["healthy_state"] == "OPEN"
    assert summary["drift_state"] == "CLOSED"
    assert summary["contract_state"] == "CLOSED"
    assert summary["gate_state_after_reset"] == "OPEN"
    assert summary["audit_ok"] is True
    assert summary["gate_history_ok"] is True

    out = tmp_path / "out"
    for name in ("INC-001.json", "triage_INC-001.md", "postmortem_INC-001.md",
                 "gate_state.json", "audit.jsonl", "golden_set.jsonl"):
        assert (out / name).exists(), name

    pm = (out / "postmortem_INC-001.md").read_text(encoding="utf-8")
    assert "PFLICHTFELD" in pm
    assert "R-inc001" in pm


def test_out_guard_refuses_unexpected_files(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "precious.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(RuntimeError):
        run_simulation.run(out)
    assert (out / "precious.txt").exists()  # nichts geloescht


def _golden_lines(path: Path) -> list[dict]:
    import json

    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_apply_golden_appends_once_and_never_duplicates(tmp_path, monkeypatch):
    import json

    golden = tmp_path / "golden_set.jsonl"
    golden.write_text(
        json.dumps({"id": "P1", "type": "fact", "query": "q", "must_refuse": False}) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(run_simulation, "GOLDEN", golden)

    out1 = tmp_path / "out1"
    summary = run_simulation.run(out1, apply_golden=True)
    assert summary["golden_applied"] is True
    assert [c["id"] for c in _golden_lines(golden)] == ["P1", "R-inc001"]
    assert [c["id"] for c in _golden_lines(out1 / "golden_set.jsonl")] == ["P1", "R-inc001"]

    # Zweiter Lauf: ID ist bereits vorhanden -> weder Original noch out-Kopie waechst.
    out2 = tmp_path / "out2"
    summary2 = run_simulation.run(out2, apply_golden=True)
    assert summary2["golden_applied"] is False
    assert [c["id"] for c in _golden_lines(golden)] == ["P1", "R-inc001"]
    assert [c["id"] for c in _golden_lines(out2 / "golden_set.jsonl")] == ["P1", "R-inc001"]


def test_golden_out_copy_without_apply_does_not_duplicate(tmp_path, monkeypatch):
    import json

    golden = tmp_path / "golden_set.jsonl"
    golden.write_text(
        json.dumps({"id": "R-inc001", "type": "regression", "query": "q", "must_refuse": False}) + "\n",
        encoding="utf-8",
    )
    before = golden.read_text(encoding="utf-8")
    monkeypatch.setattr(run_simulation, "GOLDEN", golden)

    out = tmp_path / "out"
    summary = run_simulation.run(out, apply_golden=False)
    assert summary["golden_applied"] is False
    assert golden.read_text(encoding="utf-8") == before
    assert [c["id"] for c in _golden_lines(out / "golden_set.jsonl")] == ["R-inc001"]
