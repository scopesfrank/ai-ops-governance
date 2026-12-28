#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""End-to-End-Simulation sim_001_drift_incident (Modul 3).

Spielt den kompletten Ablauf einmal durch: Stoerung injizieren ->
Monitoring erkennt Drift -> Gate CLOSED (Hermes-Contract) -> Incident INC-001
+ Triage + Runbook -> menschlicher Gate-Reset (begruendet) -> Postmortem +
neuer Regressionstest im Golden Set.

Deterministisch, lokal, ohne paid APIs. Artefakte unter ``out/``.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jinja2 import Environment, FileSystemLoader  # noqa: E402

from compliance import human_oversight, incident_triage  # noqa: E402
from compliance.audit_logger import AuditLogger  # noqa: E402
from core.models import AnswerStatus, GateState, RetrievalRecord, utcnow  # noqa: E402
from monitoring import gate_bridge  # noqa: E402
from monitoring.drift_monitor import DriftMonitor  # noqa: E402
from monitoring.rag_adapter import MockBackend  # noqa: E402

HERE = Path(__file__).resolve().parent
RUNBOOK_REL = "incidents/runbooks/rb_01_retrieval_drift.md"
POSTMORTEM_TPL_DIR = ROOT / "incidents" / "templates"
GOLDEN = ROOT / "evals" / "golden_set.jsonl"

_NEW_CASE = {
    "id": "R-inc001",
    "type": "regression",
    "query": "Wie viel RAM hat der Server SRV-01?",
    "expected_keywords": ["64", "RAM"],
    "expected_source": "netzwerk_technik.md",
    "must_refuse": False,
    "user_groups": ["all"],
    "origin": "INC-001",
}

# Bekannte Simulations-Artefakte; nur diese duerfen im --out-Verzeichnis liegen.
_ALLOWED_OUT = {
    "audit.jsonl", "audit.jsonl.anchor",
    "metrics.sqlite", "metrics.sqlite-wal", "metrics.sqlite-shm",
    "gate_state.json", "gate.key", "gate_history.jsonl",
    "INC-001.json", "triage_INC-001.md", "postmortem_INC-001.md",
    "golden_set.jsonl", "summary.json",
}
_STALE = ("audit.jsonl", "audit.jsonl.anchor", "metrics.sqlite", "metrics.sqlite-wal",
          "metrics.sqlite-shm", "gate_state.json", "gate.key", "gate_history.jsonl")


def _prepare_out(out_dir: Path) -> None:
    """Bereitet das Ausgabeverzeichnis vor - ohne fremde Dateien zu loeschen.

    Enthaelt das Verzeichnis unbekannte Eintraege, wird abgebrochen (Schutz vor
    versehentlichem Datenverlust bei falsch gewaehltem ``--out``). Nur bekannte
    Simulations-Artefakte werden fuer einen deterministischen Neustart entfernt.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    unexpected = sorted(p.name for p in out_dir.iterdir() if p.name not in _ALLOWED_OUT)
    if unexpected:
        raise RuntimeError(
            f"--out enthaelt unerwartete Dateien; Abbruch zum Schutz vor Datenverlust: {unexpected}"
        )
    for name in _STALE:
        f = out_dir / name
        if f.exists():
            f.unlink()


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def healthy_records(n: int = 20) -> list[RetrievalRecord]:
    """Antwortbarer Strom (Mock) - gesundes Retrieval."""
    backend = MockBackend()
    queries = [
        "Wie viel RAM hat der Server SRV-01?",
        "Welche Mindestlaenge muss ein Passwort haben?",
        "Um wie viel Uhr laeuft das taegliche Backup?",
        "Welches Subnetz nutzt das interne LAN?",
    ]
    out: list[RetrievalRecord] = []
    for i in range(n):
        q = queries[i % len(queries)]
        rec = backend.record(q, ["all"], user="demo", latency_ms=110.0 + i)
        out.append(rec)
    return out


def degraded_records(n: int = 45) -> list[RetrievalRecord]:
    """Injizierte Stoerung: niedrige Scores, erhoehte Ablehnung, unbelegte Antworten."""
    out: list[RetrievalRecord] = []
    for i in range(n):
        if i % 4 == 0:
            rec = RetrievalRecord(
                query="Beliebige Anfrage", user="demo", groups=["all"],
                status=AnswerStatus.ANSWERED, scores=[0.46, 0.30], grounded=False,
                sources=["netzwerk_technik.md"], latency_ms=420.0 + i,
            )
        elif i % 3 == 0:
            rec = RetrievalRecord(
                query="Beliebige Anfrage", user="demo", groups=["all"],
                status=AnswerStatus.BLOCKED_NO_EVIDENCE, scores=[0.35, 0.28],
                grounded=True, latency_ms=380.0 + i,
            )
        else:
            rec = RetrievalRecord(
                query="Beliebige Anfrage", user="demo", groups=["all"],
                status=AnswerStatus.ANSWERED, scores=[0.42, 0.35], grounded=True,
                sources=["backup_konzept.md"], latency_ms=360.0 + i,
            )
        out.append(rec)
    return out


def _open_incident(out_dir: Path, snapshot, triage: dict, logger: AuditLogger) -> dict:
    incident = {
        "id": "INC-001",
        "title": "Retrieval-Drift - Gate CLOSED",
        "severity": "SEV-2",
        "status": "investigating",
        "opened_at": _now(),
        "triggers": ["gate_closed", "retrieval_drift"],
        "runbook": RUNBOOK_REL,
        "gate_state": snapshot.state.value,
        "metrics": [m.model_dump(mode="json") for m in snapshot.metrics],
        "triage": triage,
    }
    (out_dir / "INC-001.json").write_text(json.dumps(incident, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.append("incident", "monitoring",
                  {"id": "INC-001", "severity": "SEV-2", "runbook": RUNBOOK_REL})
    return incident


def _render_postmortem(out_dir: Path, triage: dict, incident: dict, new_case: dict, added: bool) -> Path:
    env = Environment(loader=FileSystemLoader(str(POSTMORTEM_TPL_DIR)),
                      trim_blocks=True, lstrip_blocks=True)
    tpl = env.get_template("postmortem_template.md")
    text = tpl.render(
        incident_id="INC-001",
        date=_now(),
        author="operator:frank",
        severity=incident["severity"],
        summary="Retrieval-Qualitaet brach ein; das Drift-Gate schloss fail-closed (CLOSED).",
        impact="Antworten mit niedriger Belegbarkeit; Ablehnungsrate stieg kurzzeitig an.",
        timeline=(
            "- Drift injiziert und vom Monitoring erkannt.\n"
            "- Gate -> CLOSED, Hermes-Contract aktualisiert.\n"
            "- INC-001 erstellt und triagiert (SEV-2).\n"
            "- Index neu aufgebaut, Eval gegen Baseline gruen.\n"
            "- Begruendeter Gate-Reset -> OPEN."
        ),
        root_cause="Index/Embedding-Drift nach nicht freigegebener Index-Aenderung.",
        detection="Rollierendes Fenster (retrieval_similarity < critical).",
        action_items=(
            "- Reindex nur ueber freigegebene Konfiguration.\n"
            "- CI-Eval-Gate bei Modell-/Prompt-Aenderungen (eval_gate.yml).\n"
            "- Neuer Regressionstest im Golden Set."
        ),
        new_regression_test={
            "id": new_case["id"], "query": new_case["query"],
            "expectation": f"Alle Keywords {new_case['expected_keywords']} aus {new_case['expected_source']}",
            "added": added,
        },
        triage=triage,
    )
    target = out_dir / "postmortem_INC-001.md"
    target.write_text(text, encoding="utf-8")
    return target


def _golden_with_case(base_text: str, case: dict) -> tuple[str, bool]:
    """Haengt ``case`` nur an, wenn seine ID noch nicht im Golden Set steht.

    Liefert ``(neuer_text, id_bereits_vorhanden)``. Prueft die IDs ueber alle
    JSONL-Zeilen, damit weder die out-Kopie noch das Original Dubletten erhaelt.
    """
    existing_ids: set[str] = set()
    for line in base_text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            existing_ids.add(str(json.loads(line).get("id")))
        except (json.JSONDecodeError, AttributeError):
            continue
    if str(case.get("id")) in existing_ids:
        return base_text, True
    new_text = base_text.rstrip("\n") + "\n" + json.dumps(case) + "\n"
    return new_text, False


def run(out_dir: Path, apply_golden: bool = False) -> dict:
    out_dir = Path(out_dir)
    _prepare_out(out_dir)
    db = out_dir / "metrics.sqlite"
    gate_path = out_dir / "gate_state.json"
    key_path = out_dir / "gate.key"
    audit_path = out_dir / "audit.jsonl"
    logger = AuditLogger(audit_path)

    monitor = DriftMonitor(db_path=db, gate_path=gate_path, key_path=key_path)
    summary: dict = {"out_dir": str(out_dir)}

    # 1. Gesunder Strom -> OPEN
    monitor.add_records(healthy_records())
    snap_open = monitor.evaluate()
    logger.append("gate_change", "monitoring", {"to": snap_open.state.value, "reason": snap_open.reason})

    # 2. Stoerung injizieren -> Drift -> CLOSED
    monitor.add_records(degraded_records())
    snap_closed = monitor.evaluate()
    logger.append("gate_change", "monitoring",
                  {"to": snap_closed.state.value, "reason": snap_closed.reason})
    contract = gate_bridge.read_gate_state(gate_path)

    # 3. Automatische Incident-Erstellung + Triage
    triage = incident_triage.triage(
        "SEV-2", ["gate_closed", "retrieval_drift"], description=snap_closed.reason,
        incident_id="INC-001",
    )
    (out_dir / "triage_INC-001.md").write_text(triage["draft"], encoding="utf-8")
    incident = _open_incident(out_dir, snap_closed, triage, logger)

    # 4. Menschlicher Eingriff (begruendeter Gate-Reset)
    reset = human_oversight.reset_gate(
        reason="Retrieval-Index nach Reindex neu aufgebaut; Eval gegen Baseline gruen",
        operator="operator:frank", gate_path=gate_path, key_path=key_path, logger=logger,
    )
    gate_open_after = gate_bridge.read_gate_state(gate_path)

    # 5. Postmortem + neuer Regressionstest (ID wird vor jedem Anhaengen geprueft)
    base_text = GOLDEN.read_text(encoding="utf-8")
    new_cases_text, case_present = _golden_with_case(base_text, _NEW_CASE)
    (out_dir / "golden_set.jsonl").write_text(new_cases_text, encoding="utf-8")
    added = bool(apply_golden and not case_present)
    if added:
        GOLDEN.write_text(new_cases_text, encoding="utf-8")
    postmortem = _render_postmortem(out_dir, triage, incident, _NEW_CASE, added)

    verify = logger.verify()
    history = gate_bridge.verify_history(path=out_dir / "gate_history.jsonl", key_path=key_path)
    summary.update({
        "healthy_state": snap_open.state.value,
        "drift_state": snap_closed.state.value,
        "contract_state": contract["state"],
        "contract_verified": gate_bridge.verify_contract(
            contract, gate_bridge.load_or_create_key(key_path)),
        "incident_id": incident["id"],
        "severity": incident["severity"],
        "reportable": triage["reportable"],
        "filing_deadline": triage["filing_deadline"],
        "runbook": RUNBOOK_REL,
        "reset_audit_seq": reset["audit_seq"],
        "gate_state_after_reset": gate_open_after["state"],
        "postmortem": str(postmortem),
        "golden_set_out": str(out_dir / "golden_set.jsonl"),
        "golden_applied": added,
        "audit_ok": verify["ok"],
        "audit_entries": verify["entries"],
        "gate_history_ok": history["ok"],
        "gate_history_records": history["records"],
    })
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Incident-Simulation sim_001_drift_incident")
    ap.add_argument("--out", default=str(HERE / "out"))
    ap.add_argument("--apply-golden", action="store_true",
                    help="neuen Regressionstest in evals/golden_set.jsonl uebernehmen")
    args = ap.parse_args(argv)

    summary = run(Path(args.out), apply_golden=args.apply_golden)
    print("== Simulation sim_001_drift_incident ==")
    for k in ("healthy_state", "drift_state", "contract_state", "incident_id",
              "severity", "gate_state_after_reset", "audit_ok", "golden_applied"):
        print(f"  {k}: {summary[k]}")
    print(f"  artefakte: {summary['out_dir']}")

    ok = (
        summary["healthy_state"] == "OPEN"
        and summary["drift_state"] == "CLOSED"
        and summary["contract_state"] == "CLOSED"
        and summary["gate_state_after_reset"] == "OPEN"
        and summary["audit_ok"]
        and summary["gate_history_ok"]
    )
    print(f"SIM={'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
