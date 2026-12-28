from __future__ import annotations

import json

from core.models import GateSnapshot, GateState
from monitoring import gate_bridge


def _snap(state: GateState, reason: str = "test") -> GateSnapshot:
    return GateSnapshot(
        state=state, action_authorized=(state == GateState.OPEN),
        hard_block=(state == GateState.CLOSED), reason=reason,
        metrics=[], window_size=50, window_n=3,
    )


def test_write_verify_and_chain(tmp_path):
    gate = tmp_path / "gate_state.json"
    key = tmp_path / "gate.key"

    rec1 = gate_bridge.write_gate_state(_snap(GateState.OPEN), path=gate, key_path=key)
    assert rec1["sequence"] == 1
    assert rec1["state"] == "OPEN"

    rec2 = gate_bridge.write_gate_state(_snap(GateState.CLOSED), path=gate, key_path=key)
    assert rec2["sequence"] == 2
    assert rec2["prev_hash"] == rec1["hash"]

    stored = gate_bridge.read_gate_state(gate)
    key_bytes = gate_bridge.load_or_create_key(key)
    assert gate_bridge.verify_contract(stored, key_bytes) is True


def test_tamper_detected(tmp_path):
    gate = tmp_path / "gate_state.json"
    key = tmp_path / "gate.key"
    gate_bridge.write_gate_state(_snap(GateState.OPEN), path=gate, key_path=key)

    data = json.loads(gate.read_text(encoding="utf-8"))
    data["state"] = "CLOSED"  # nachtraegliche Manipulation
    gate.write_text(json.dumps(data), encoding="utf-8")

    key_bytes = gate_bridge.load_or_create_key(key)
    assert gate_bridge.verify_contract(data, key_bytes) is False


def test_hermes_should_block():
    # Fail-closed: nur OPEN autorisiert.
    assert gate_bridge.hermes_should_block("CLOSED") is True
    assert gate_bridge.hermes_should_block("ERROR") is True
    assert gate_bridge.hermes_should_block("BASELINE") is True
    assert gate_bridge.hermes_should_block("DEGRADED") is True
    assert gate_bridge.hermes_should_block("OPEN") is False


def test_corrupt_history_line_reports_ok_false(tmp_path):
    gate = tmp_path / "gate_state.json"
    key = tmp_path / "gate.key"
    gate_bridge.write_gate_state(_snap(GateState.OPEN), path=gate, key_path=key)
    gate_bridge.write_gate_state(_snap(GateState.CLOSED), path=gate, key_path=key)
    hist = tmp_path / "gate_history.jsonl"

    lines = hist.read_text(encoding="utf-8").splitlines()
    hist.write_text(lines[0] + "\n" + lines[1][:15], encoding="utf-8")

    res = gate_bridge.verify_history(path=hist, key_path=key)
    assert res["ok"] is False
    assert res["broken_at"] == 2
    assert "corrupt" in res["reason"]


def test_history_chain_verified_and_tamper(tmp_path):
    gate = tmp_path / "gate_state.json"
    key = tmp_path / "gate.key"
    gate_bridge.write_gate_state(_snap(GateState.OPEN), path=gate, key_path=key)
    gate_bridge.write_gate_state(_snap(GateState.CLOSED), path=gate, key_path=key)

    hist = tmp_path / "gate_history.jsonl"
    assert hist.exists()
    assert gate_bridge.verify_history(path=hist, key_path=key)["ok"] is True

    lines = hist.read_text(encoding="utf-8").splitlines()
    rec = json.loads(lines[1])
    rec["state"] = "OPEN"  # Manipulation in der Historie
    lines[1] = json.dumps(rec, sort_keys=True)
    hist.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert gate_bridge.verify_history(path=hist, key_path=key)["ok"] is False


def test_truncated_tail_without_newline_detected(tmp_path):
    gate = tmp_path / "gate_state.json"
    key = tmp_path / "gate.key"
    gate_bridge.write_gate_state(_snap(GateState.OPEN), path=gate, key_path=key)
    gate_bridge.write_gate_state(_snap(GateState.CLOSED), path=gate, key_path=key)
    hist = tmp_path / "gate_history.jsonl"

    text = hist.read_text(encoding="utf-8")
    assert text.endswith("\n")
    hist.write_text(text.rstrip("\n"), encoding="utf-8")

    res = gate_bridge.verify_history(path=hist, key_path=key)
    assert res["ok"] is False
    assert res["broken_at"] == 2
    assert "newline" in res["reason"]
    assert res["records"] == 2


def test_missing_last_contract_in_history_detected(tmp_path):
    gate = tmp_path / "gate_state.json"
    key = tmp_path / "gate.key"
    gate_bridge.write_gate_state(_snap(GateState.OPEN), path=gate, key_path=key)
    gate_bridge.write_gate_state(_snap(GateState.CLOSED), path=gate, key_path=key)
    hist = tmp_path / "gate_history.jsonl"

    lines = hist.read_text(encoding="utf-8").splitlines()
    hist.write_text(lines[0] + "\n", encoding="utf-8")

    res = gate_bridge.verify_history(path=hist, key_path=key)
    assert res["ok"] is False
    assert res["broken_at"] == 2
    assert "missing contract" in res["reason"]
    assert res["records"] == 1


def test_sequence_gap_detected(tmp_path):
    gate = tmp_path / "gate_state.json"
    key = tmp_path / "gate.key"
    gate_bridge.write_gate_state(_snap(GateState.OPEN), path=gate, key_path=key)
    gate_bridge.write_gate_state(_snap(GateState.DEGRADED), path=gate, key_path=key)
    gate_bridge.write_gate_state(_snap(GateState.CLOSED), path=gate, key_path=key)
    hist = tmp_path / "gate_history.jsonl"

    lines = hist.read_text(encoding="utf-8").splitlines()
    hist.write_text(lines[0] + "\n" + lines[2] + "\n", encoding="utf-8")

    res = gate_bridge.verify_history(path=hist, key_path=key)
    assert res["ok"] is False
    assert res["broken_at"] == 3
    assert "sequence gap" in res["reason"]