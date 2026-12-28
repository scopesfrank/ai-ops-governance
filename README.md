🌐 [English](README.md) · [Deutsch](README.de.md)

# ai-ops-governance

[![CI](https://github.com/scopesfrank/ai-ops-governance/actions/workflows/ci.yml/badge.svg)](https://github.com/scopesfrank/ai-ops-governance/actions/workflows/ci.yml)

> **Companion repo: [hermes-governance-framework](https://github.com/scopesfrank/hermes-governance-framework)** -
> the generic fail-closed gate layer (release, compliance and publishing gates, attestation).
> This repo applies governance to *operating* a local RAG system: drift monitoring, eval gates,
> incident process, EU AI Act duties.

**Governance-as-code** for a local RAG system: quality thresholds, incident processes and
central EU AI Act duties are not documented as a static policy collection - they are
**enforced** through code, CI pipelines and automatically generated evidence artefacts.
Model approvals are kept as a versioned manifest (`config/model_manifest.yaml`).

> **Status: sanitized reference project.** No production code, no real data and no
> credentials; a gitleaks pre-commit hook checks commits for secrets (`.pre-commit-config.yaml`).
> Local reference project. No paid APIs, no cloud services in runtime operation (the CI runs on
> GitHub Actions); LLM/embedding calls run deterministically against fixtures. See
> [DISCLAIMER.md](DISCLAIMER.md).

---

## Architecture

```mermaid
flowchart TD
    RAG["local-rag-rbac<br/>RAG + RBAC + grounded generation"] --> MON["Module 1 · Monitoring<br/>rolling window"]
    MON -->|metrics| SM{"state machine<br/>OPEN · DEGRADED · CLOSED"}
    SM -->|"state=CLOSED"| GATE["runtime/gate_state.json<br/>Hermes contract (signed)"]
    GATE --> HERMES["Hermes / orchestration<br/>blocks or fallback"]
    MON --> PMM["Module 4 · PMM report<br/>Art. 72"]
    SM -->|drift| INC["Module 3 · Incident<br/>INC-xxx + triage (Art. 73)"]
    INC --> RB["runbook rb_01 + override"]
    RB --> AUDIT["Module 4 · Audit log<br/>Art. 12 (hash-chained)"]
    EVAL["Module 2 · Eval suite<br/>golden_set vs. baseline"] -->|CI gate| MERGE["merge block on regression"]
    DOCS["Module 4 · Doc generation<br/>Art. 11 / Annex IV"] --> REPORTS["runtime/reports/"]
```

## The four modules

| Module | Purpose | Key files |
|---|---|---|
| **1 · Drift & quality monitoring** | Rolling window, metrics, `OPEN/DEGRADED/CLOSED` state machine with hysteresis, bridge to the Hermes gate contract | `monitoring/` |
| **2 · Eval suite in CI** | Golden set, baseline, regression gate on model/prompt changes | `evals/`, `.github/workflows/eval_gate.yml` |
| **3 · Incident process as code** | SEV taxonomy, runbook, postmortem template, end-to-end simulation | `incidents/` |
| **4 · Operational regulatory duties** | Art. 11/12/14/72/73: doc generation, audit log, human oversight, PMM, triage | `compliance/` |

## Reused contracts (neighbouring repos)

- **`hermes-governance-framework`**: gate discipline `BASELINE/OPEN/CLOSED/ERROR`,
  fail-closed, read-only gate, state-after-success; evidence-record format.
- **`local-rag-rbac`**: `Hit`/answer structures (`status`, `scores`, `sources`,
  `grounded`), audit metadata, eval dataset shape.
- **`devsecops-showcase`**: CI workflow patterns (gate = exit code, minimal permissions).

Details: [ARCHITECTURE.md](ARCHITECTURE.md).

---

## Quickstart

Prerequisite: Python 3.12 with `pip install -r requirements-dev.txt`
(on this machine, `local-rag-rbac/.venv` is already set up accordingly).

```bash
# 1. Tests (unit + integration)
python -m pytest -q

# 2. Evaluation gate against the baseline (exit != 0 on regression)
python evals/run_eval.py

# 3. Incident simulation (end-to-end: drift -> CLOSED -> INC-001 -> reset)
python incidents/simulations/sim_001_drift_incident/run_simulation.py

# 4. Technical documentation (Art. 11 / Annex IV)
python compliance/docs_gen/build_tech_doc.py
```

### CLI (Typer) - every module in one place

```bash
python cli.py monitor run                 # window over the golden set -> gate
python cli.py gate check                  # read contract + verify signature (exit 1 = BLOCK)
python cli.py eval                        # Module 2
python cli.py sim --apply-golden          # Module 3 (regression test into the golden set)
python cli.py audit verify                # Art. 12 hash chain
python cli.py oversight reset-gate --reason "Index neu aufgebaut" --operator operator:frank
python cli.py pmm report                  # Art. 72
python cli.py triage --severity SEV-2     # Art. 73 (deadline + draft report)
python cli.py docs build                  # Art. 11
```

## State machine

| Metric | Warn | Critical | Direction |
|---|---|---|---|
| `retrieval_similarity` | 0.60 | 0.50 | below |
| `groundedness` | 0.85 | 0.70 | below |
| `refusal_rate` | 0.30 | 0.50 | above (+ optional lower bound) |
| `error_rate` | 0.05 | 0.15 | above (technical errors -> fail-closed) |

- **OPEN** = all metrics healthy -> action authorised.
- **DEGRADED** = warning level -> safe fallback recommended.
- **CLOSED** = at least one metric critical -> **gate blocks** (Hermes reads the contract).
- **Hysteresis**: recovery must pass the threshold by `recovery_margin` (no flapping).

Configuration: [`config/thresholds.yaml`](config/thresholds.yaml).

## EU AI Act - mapping

| Article | Implementation |
|---|---|
| **Art. 12** (record-keeping) | `compliance/audit_logger.py` - append-only, hash-chained JSONL |
| **Art. 14** (human oversight) | `compliance/human_oversight.py` - `approve`/`reject`/`reset-gate` with mandatory justification |
| **Art. 72** (post-market monitoring) | `compliance/pmm_reporter.py` - versioned Markdown report |
| **Art. 73** (reporting logic) | `compliance/incident_triage.py` + `config/ai_act_rules.yaml` (2/10/15 days) |
| **Art. 11 + Annex IV** (technical documentation) | `compliance/docs_gen/` - Jinja2 template + generator |

## Repository layout

```
ai-ops-governance/
├── config/            thresholds.yaml · model_manifest.yaml · ai_act_rules.yaml
├── core/              models.py · config.py · hashing.py · mock_rag.py (fixtures)
├── monitoring/        metrics.py · drift_monitor.py · gate_bridge.py · rag_adapter.py
├── evals/             golden_set.jsonl · baseline_scores.json · run_eval.py
├── incidents/         taxonomy.yaml · runbooks/ · templates/ · simulations/sim_001_drift_incident/
├── compliance/        audit_logger.py · human_oversight.py · pmm_reporter.py · incident_triage.py · docs_gen/
├── runtime/           (runtime: gate_state.json, logs/, reports/, metrics.sqlite)
├── cli.py             central Typer CLI
└── .github/workflows/ ci.yml · eval_gate.yml · build_compliance_docs.yml
```

## Determinism

Tests and CI run without Ollama/Qdrant: `monitoring/rag_adapter.py` encapsulates the
`local-rag-rbac`-compatible interface; the `MockBackend` returns
reproducible fixtures. A real run against the pipeline is optionally possible via
`SiblingRepoBackend` (requires an indexed store) - with no silent
fallback: if Ollama/Qdrant are missing, the backend raises a clear error.

## License

MIT - see [LICENSE](LICENSE).
