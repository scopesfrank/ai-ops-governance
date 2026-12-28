🌐 [English](README.md) · [Deutsch](README.de.md)

# ai-ops-governance

[![CI](https://github.com/scopesfrank/ai-ops-governance/actions/workflows/ci.yml/badge.svg)](https://github.com/scopesfrank/ai-ops-governance/actions/workflows/ci.yml)

> **Bekanntes Nachbar-Repo: [hermes-governance-framework](https://github.com/scopesfrank/hermes-governance-framework)** -
> die allgemeine Fail-Closed-Gate-Schicht (Release-, Compliance- und Publishing-Gates, Attestierung).
> Dieses Repo uebertraegt Governance auf den *Betrieb* eines lokalen RAG-Systems: Drift-Monitoring,
> Eval-Gates, Incident-Prozess, EU-AI-Act-Pflichten.

**Governance-as-Code** fuer ein lokales RAG-System: Qualitaetsschwellen, Incident-Prozesse
und zentrale EU-AI-Act-Pflichten werden nicht als statische Policy-Sammlung dokumentiert,
sondern ueber Code, CI-Pipelines und automatisch generierte Nachweis-Artefakte **durchgesetzt**.
Modell-Freigaben werden als versioniertes Manifest gefuehrt (`config/model_manifest.yaml`).

> **Status: sanitisiertes Referenzprojekt.** Kein Produktivcode, keine echten Daten und keine
> Zugangsdaten; ein gitleaks-Pre-Commit-Hook prueft Commits auf Secrets (`.pre-commit-config.yaml`).
> Lokales Referenz-Projekt. Keine paid APIs, keine Cloud-Dienste im Laufzeitbetrieb (die CI laeuft
> auf GitHub Actions); LLM-/Embedding-Aufrufe laufen deterministisch gegen Fixtures. Siehe
> [DISCLAIMER.md](DISCLAIMER.md).

---

## Architektur

```mermaid
flowchart TD
    RAG["local-rag-rbac<br/>RAG + RBAC + grounded Generation"] --> MON["Modul 1 · Monitoring<br/>rollierendes Fenster"]
    MON -->|Metriken| SM{"Zustandsmaschine<br/>OPEN · DEGRADED · CLOSED"}
    SM -->|"state=CLOSED"| GATE["runtime/gate_state.json<br/>Hermes-Contract (signiert)"]
    GATE --> HERMES["Hermes / Orchestrierung<br/>blockt oder Fallback"]
    MON --> PMM["Modul 4 · PMM-Bericht<br/>Art. 72"]
    SM -->|Drift| INC["Modul 3 · Incident<br/>INC-xxx + Triage (Art. 73)"]
    INC --> RB["Runbook rb_01 + Override"]
    RB --> AUDIT["Modul 4 · Audit-Log<br/>Art. 12 (hash-verkettet)"]
    EVAL["Modul 2 · Eval-Suite<br/>golden_set vs. Baseline"] -->|CI-Gate| MERGE["Merge-Block bei Regression"]
    DOCS["Modul 4 · Doku-Gen<br/>Art. 11 / Anhang IV"] --> REPORTS["runtime/reports/"]
```

## Die vier Module

| Modul | Zweck | Kern-Dateien |
|---|---|---|
| **1 · Drift- & Qualitaetsmonitoring** | Rollierendes Fenster, Metriken, Zustandsmaschine `OPEN/DEGRADED/CLOSED` mit Hysterese, Bruecke zum Hermes-Gate-Contract | `monitoring/` |
| **2 · Eval-Suite in der CI** | Golden Set, Baseline, Regression-Gate bei Modell-/Prompt-Aenderungen | `evals/`, `.github/workflows/eval_gate.yml` |
| **3 · Incident-Prozess als Code** | SEV-Taxonomie, Runbook, Postmortem-Template, End-to-End-Simulation | `incidents/` |
| **4 · Operative Regulatorik** | Art. 11/12/14/72/73: Doku-Gen, Audit-Log, Human Oversight, PMM, Triage | `compliance/` |

## Wiederverwendete Contracts (Nachbar-Repos)

- **`hermes-governance-framework`**: Gate-Disziplin `BASELINE/OPEN/CLOSED/ERROR`,
  fail-closed, read-only Gate, state-after-success; Evidence-Record-Format.
- **`local-rag-rbac`**: `Hit`-/Antwort-Strukturen (`status`, `scores`, `sources`,
  `grounded`), Audit-Metadaten, Eval-Dataset-Form.
- **`devsecops-showcase`**: CI-Workflow-Patterns (Gate = Exit-Code, minimale Rechte).

Details: [ARCHITECTURE.md](ARCHITECTURE.md).

---

## Quickstart

Voraussetzung: Python 3.12 mit `pip install -r requirements-dev.txt`
(auf diesem Rechner ist `local-rag-rbac/.venv` bereits passend eingerichtet).

```bash
# 1. Tests (Unit + Integration)
python -m pytest -q

# 2. Evaluations-Gate gegen Baseline (Exit != 0 bei Regression)
python evals/run_eval.py

# 3. Incident-Simulation (End-to-End: Drift -> CLOSED -> INC-001 -> Reset)
python incidents/simulations/sim_001_drift_incident/run_simulation.py

# 4. Technische Dokumentation (Art. 11 / Anhang IV)
python compliance/docs_gen/build_tech_doc.py
```

### CLI (Typer) - alle Module an einem Ort

```bash
python cli.py monitor run                 # Fenster ueber Golden Set -> Gate
python cli.py gate check                  # Contract lesen + Signatur pruefen (Exit 1 = BLOCK)
python cli.py eval                        # Modul 2
python cli.py sim --apply-golden          # Modul 3 (Regressionstest ins Golden Set)
python cli.py audit verify                # Art. 12 Hash-Kette
python cli.py oversight reset-gate --reason "Index neu aufgebaut" --operator operator:frank
python cli.py pmm report                  # Art. 72
python cli.py triage --severity SEV-2     # Art. 73 (Frist + Meldeentwurf)
python cli.py docs build                  # Art. 11
```

## Zustandsmaschine

| Metrik | Warn | Kritisch | Richtung |
|---|---|---|---|
| `retrieval_similarity` | 0.60 | 0.50 | below |
| `groundedness` | 0.85 | 0.70 | below |
| `refusal_rate` | 0.30 | 0.50 | above (+ optionale Untergrenze) |
| `error_rate` | 0.05 | 0.15 | above (technische Fehler -> fail-closed) |

- **OPEN** = alle Metriken gesund -> Aktion autorisiert.
- **DEGRADED** = Warnstufe -> sicherer Fallback empfohlen.
- **CLOSED** = mindestens eine Metrik kritisch -> **Gate blockt** (Hermes liest den Contract).
- **Hysterese**: Erholung muss die Schwelle um `recovery_margin` passieren (kein Flackern).

Konfiguration: [`config/thresholds.yaml`](config/thresholds.yaml).

## EU AI Act - Zuordnung

| Artikel | Umsetzung |
|---|---|
| **Art. 12** (Protokollierung) | `compliance/audit_logger.py` - append-only, Hash-verkettetes JSONL |
| **Art. 14** (Menschliche Aufsicht) | `compliance/human_oversight.py` - `approve`/`reject`/`reset-gate` mit Pflichtbegruendung |
| **Art. 72** (Post-Market-Monitoring) | `compliance/pmm_reporter.py` - versionierter Markdown-Bericht |
| **Art. 73** (Meldelogik) | `compliance/incident_triage.py` + `config/ai_act_rules.yaml` (2/10/15 Tage) |
| **Art. 11 + Anhang IV** (Techn. Doku) | `compliance/docs_gen/` - Jinja2-Template + Generator |

## Repository-Layout

```
ai-ops-governance/
├── config/            thresholds.yaml · model_manifest.yaml · ai_act_rules.yaml
├── core/              models.py · config.py · hashing.py · mock_rag.py (Fixtures)
├── monitoring/        metrics.py · drift_monitor.py · gate_bridge.py · rag_adapter.py
├── evals/             golden_set.jsonl · baseline_scores.json · run_eval.py
├── incidents/         taxonomy.yaml · runbooks/ · templates/ · simulations/sim_001_drift_incident/
├── compliance/        audit_logger.py · human_oversight.py · pmm_reporter.py · incident_triage.py · docs_gen/
├── runtime/           (Laufzeit: gate_state.json, logs/, reports/, metrics.sqlite)
├── cli.py             zentrale Typer-CLI
└── .github/workflows/ ci.yml · eval_gate.yml · build_compliance_docs.yml
```

## Determinismus

Tests und CI laufen ohne Ollama/Qdrant: `monitoring/rag_adapter.py` kapselt die
`local-rag-rbac`-kompatible Schnittstelle; das `MockBackend` liefert
reproduzierbare Fixtures. Ein echter Lauf gegen die Pipeline ist optional ueber
`SiblingRepoBackend` moeglich (erfordert indizierten Store) - ohne stillen
Fallback: fehlt Ollama/Qdrant, wirft das Backend einen klaren Fehler.

## Lizenz

MIT - siehe [LICENSE](LICENSE).
