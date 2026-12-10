# Changelog

Alle nennenswerten Aenderungen an diesem Projekt.

## [1.0.0] - 2026-12-10

### Added
- **Modul 1 - Drift-/Qualitaetsmonitoring**: rollierendes Fenster, Metriken
  (retrieval_similarity, ground_edness, refusal_rate), Zustandsmaschine
  OPEN/DEGRADED/CLOSED mit Hysterese, Hermes-Gate-Contract
  (`runtime/gate_state.json`, HMAC-signiert, hash-verkettet).
- **Modul 2 - Eval-Suite in der CI**: `golden_set.jsonl`, `baseline_scores.json`,
  `run_eval.py` mit Regression-Gate; `.github/workflows/eval_gate.yml`.
- **Modul 3 - Incident-Prozess**: `taxonomy.yaml` (SEV-1..4), Runbook
  `rb_01_retrieval_drift.md`, Postmortem-Template (Pflicht-Regressionstest),
  End-to-End-Simulation `sim_001_drift_incident`.
- **Modul 4 - EU AI Act**: `audit_logger` (Art. 12, hash-verkettet),
  `human_oversight` (Art. 14), `pmm_reporter` (Art. 72), `incident_triage`
  (Art. 73), `docs_gen` (Art. 11 / Anhang IV).
- CLI (`cli.py`, Typer) als zentrale Bedienung aller Module.

### Kontrakte (Wiederverwendung)
- Gate-Semantik aus `hermes-governance-framework` (`BASELINE/OPEN/CLOSED/ERROR`).
- Retrieval-/Antwort-Strukturen aus `local-rag-rbac`.
- CI-Patterns aus `devsecops-showcase`.