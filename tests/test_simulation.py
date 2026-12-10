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