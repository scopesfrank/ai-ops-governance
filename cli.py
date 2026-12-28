#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ai-ops-governance CLI (Typer).

Bindet alle vier Module zusammen:
    python cli.py monitor run          # Monitoring ueber das Golden Set
    python cli.py gate check           # Hermes-Gate-Contract pruefen
    python cli.py eval                 # Evaluations-Gate (Modul 2)
    python cli.py sim                  # Incident-Simulation (Modul 3)
    python cli.py audit verify         # Audit-Hash-Kette pruefen
    python cli.py oversight reset-gate --reason ... --operator ...
    python cli.py pmm report           # Post-Market-Monitoring-Bericht
    python cli.py triage --severity SEV-2
    python cli.py docs build           # Anhang-IV-Dokumentation
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import typer  # noqa: E402

from core.config import RUNTIME_DIR  # noqa: E402

app = typer.Typer(no_args_is_help=True, add_completion=False,
                  help="Governance-as-Code fuer ein lokales RAG-System.")
monitor_app = typer.Typer(help="Drift- & Qualitaetsmonitoring (Modul 1).")
oversight_app = typer.Typer(help="Menschliche Aufsicht / Override (Art. 14).")
pmm_app = typer.Typer(help="Post-Market-Monitoring (Art. 72).")
docs_app = typer.Typer(help="Technische Dokumentation (Art. 11).")
gate_app = typer.Typer(help="Hermes-Gate-Contract.")
audit_app = typer.Typer(help="Audit-Log (Art. 12).")
app.add_typer(monitor_app, name="monitor")
app.add_typer(oversight_app, name="oversight")
app.add_typer(pmm_app, name="pmm")
app.add_typer(docs_app, name="docs")
app.add_typer(gate_app, name="gate")
app.add_typer(audit_app, name="audit")


@monitor_app.command("run")
def monitor_run(golden: str = str(ROOT / "evals" / "golden_set.jsonl")) -> None:
    """Speist das Golden Set ins Monitoring und bewertet das Fenster."""
    from evals.run_eval import load_golden
    from monitoring.drift_monitor import DriftMonitor
    from monitoring.rag_adapter import MockBackend

    backend = MockBackend()
    monitor = DriftMonitor()
    for case in load_golden(Path(golden)):
        monitor.add_record(backend.record(case["query"], case.get("user_groups", ["all"])))
    snap = monitor.evaluate()
    metrics = {e.name: round(e.value, 3) for e in snap.metrics}
    typer.echo(f"state={snap.state.value} window={snap.window_n} metrics={metrics}")
    typer.echo(f"reason={snap.reason}")
    typer.echo(f"gate_state={RUNTIME_DIR / 'gate_state.json'}")


@gate_app.command("check")
def gate_check(path: str = str(RUNTIME_DIR / "gate_state.json"),
               key: str = str(RUNTIME_DIR / "gate.key")) -> None:
    """Liest und verifiziert den Gate-Contract; Exit 1 wenn blockierend."""
    from monitoring import gate_bridge

    p = Path(path)
    if not p.exists():
        typer.echo(f"GATE=ERROR Grund: {p} existiert nicht", err=True)
        raise typer.Exit(code=2)
    record = gate_bridge.read_gate_state(p)
    key_bytes = gate_bridge.load_or_create_key(key)
    verified = gate_bridge.verify_contract(record, key_bytes)
    hist = gate_bridge.verify_history(path=p.with_name("gate_history.jsonl"), key=key_bytes)
    typer.echo(f"state={record['state']} verified={verified} sequence={record['sequence']}")
    typer.echo(f"history_ok={hist['ok']} history_records={hist['records']}")
    typer.echo(f"reason={record['reason']}")
    block = (not verified) or (not hist["ok"]) or gate_bridge.hermes_should_block(record["state"])
    typer.echo(f"ACTION={'BLOCK' if block else 'ALLOW'}")
    raise typer.Exit(code=1 if block else 0)


@app.command("eval")
def eval_cmd(update_baseline: bool = False) -> None:
    """Evaluations-Gate (Modul 2) ausfuehren."""
    from evals import run_eval

    argv = ["--update-baseline"] if update_baseline else []
    try:
        code = run_eval.main(argv)
    except ValueError as exc:
        typer.echo(f"FEHLER: {exc}", err=True)
        raise typer.Exit(code=2)
    raise typer.Exit(code=code)


@app.command("sim")
def sim_cmd(apply_golden: bool = False) -> None:
    """Incident-Simulation sim_001 (Modul 3) ausfuehren."""
    sys.path.insert(0, str(ROOT / "incidents" / "simulations" / "sim_001_drift_incident"))
    import run_simulation  # type: ignore

    argv = ["--apply-golden"] if apply_golden else []
    raise typer.Exit(code=run_simulation.main(argv))


@audit_app.command("verify")
def audit_verify(path: str = str(RUNTIME_DIR / "logs" / "audit.jsonl")) -> None:
    """Hash-Kette des Audit-Logs verifizieren (Art. 12)."""
    from compliance.audit_logger import AuditLogger

    res = AuditLogger(path).verify()
    typer.echo(json.dumps(res, ensure_ascii=False))
    raise typer.Exit(code=0 if res["ok"] else 1)


@oversight_app.command("approve")
def oversight_approve(target: str, reason: str = typer.Option(..., "--reason", "-r"),
                      operator: str = typer.Option(..., "--operator", "-o")) -> None:
    from compliance.human_oversight import approve

    res = approve(target, reason, operator)
    typer.echo(json.dumps(res, ensure_ascii=False))


@oversight_app.command("reject")
def oversight_reject(target: str, reason: str = typer.Option(..., "--reason", "-r"),
                     operator: str = typer.Option(..., "--operator", "-o")) -> None:
    from compliance.human_oversight import reject

    res = reject(target, reason, operator)
    typer.echo(json.dumps(res, ensure_ascii=False))


@oversight_app.command("reset-gate")
def oversight_reset(reason: str = typer.Option(..., "--reason", "-r"),
                    operator: str = typer.Option(..., "--operator", "-o")) -> None:
    from compliance.human_oversight import reset_gate

    res = reset_gate(reason, operator)
    typer.echo(f"gate_state={res['gate_state']['state']} sequence={res['gate_state']['sequence']}")


@pmm_app.command("report")
def pmm_report() -> None:
    from compliance.pmm_reporter import build_report

    typer.echo(f"REPORT={build_report()}")


@app.command("triage")
def triage_cmd(severity: str = typer.Option(..., "--severity", "-s"),
               description: str = "", incident_id: str = "") -> None:
    from compliance.incident_triage import triage

    try:
        res = triage(severity, [], description=description, incident_id=incident_id or None)
    except ValueError as exc:
        typer.echo(f"FEHLER: {exc}", err=True)
        raise typer.Exit(code=2)
    typer.echo(f"severity={res['severity']} reportable={res['reportable']} "
               f"deadline_days={res['deadline_days']} filing_deadline={res['filing_deadline']}")
    typer.echo(res["draft"])


@docs_app.command("build")
def docs_build(out: str = str(RUNTIME_DIR / "reports" / "annex_iv_technical_documentation.md")) -> None:
    from compliance.docs_gen.build_tech_doc import build

    try:
        target = build(out_path=out)
    except ValueError as exc:
        typer.echo(f"FEHLER: {exc}", err=True)
        raise typer.Exit(code=2)
    typer.echo(f"DOC={target}")


if __name__ == "__main__":
    app()
