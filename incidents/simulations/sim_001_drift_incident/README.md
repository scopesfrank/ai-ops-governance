# Simulation sim_001_drift_incident

End-to-End-Simulation eines Retrieval-Drift-Vorfalls (Modul 3). Ein Lauf
durchspielt die vollstaendige Kette:

1. **Injektion** - ein degradierter Retrieval-/Antwort-Strom wird in das
   Monitoring gespeist (niedrigere Scores, Ablehnungs-/Groundedness-Einbruch).
2. **Erkennung** - das Monitoring erkennt die Drift; das Gate springt auf
   `CLOSED` und der Hermes-Gate-Contract (`out/gate_state.json`) wird
   aktualisiert.
3. **Incident** - automatische Erstellung `INC-001` mit Triage (Art. 73) und
   Verknuepfung zum Runbook `rb_01_retrieval_drift.md`.
4. **Menschlicher Eingriff** - begruendeter Gate-Reset ueber die Override-Logik
   (`compliance/human_oversight.reset_gate`, Operator + Begruendung im Audit-Log).
5. **Nachbereitung** - ausgerendertes Postmortem + neuer Testfall im Golden Set.

## Ausfuehren
```bash
python incidents/simulations/sim_001_drift_incident/run_simulation.py
python incidents/simulations/sim_001_drift_incident/run_simulation.py --apply-golden
```

Alle Artefakte landen unter `out/`. Mit `--apply-golden` wird der neue
Regressionstest zusaetzlich (dedupliziert) in `evals/golden_set.jsonl`
uebernommen.
