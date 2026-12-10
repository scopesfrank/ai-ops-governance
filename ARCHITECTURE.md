# Architektur (detailliert)

Diese Datei dokumentiert, **welche Schnittstellen und Bausteine aus welchem
Nachbar-Repo uebernommen** wurden, und wie die Daten durch die vier Module
fliessen.

## 1. Wiederverwendungs-Matrix

| Baustein | Quelle | Uebernahme in `ai-ops-governance` |
|---|---|---|
| Gate-Zustaende `BASELINE/OPEN/CLOSED/ERROR`, fail-closed | `hermes-governance-framework/gate/release_gate.py`, `docs/gate-state-machine.md` | `core/models.py:GateState`, `monitoring/drift_monitor.py`; `DEGRADED` ergaenzt |
| Evidence-Record (JSON, atomic swap, sha256) | `hermes-governance-framework/compliance/prepublish_gate.py` | `monitoring/gate_bridge.py` (Contract + Signatur + Hash-Kette) |
| Four-eyes / Attestation / Break-glass-Idee | `hermes-governance-framework/compliance/workflow_gate.py` | `compliance/human_oversight.py` (Override mit Pflichtbegruendung) |
| `Hit`-Datenmodell (`source`, `page`, `acl`, `score`) | `local-rag-rbac/store.py` | `core/models.py:RetrievalRecord` |
| Antwort-/Gate-Struktur (`status`, `grounded`, `sources`) | `local-rag-rbac/generate.py` | `monitoring/rag_adapter.py` (Adapter-Grenze) |
| Audit-Metadaten (JSONL) | `local-rag-rbac/audit.py` | `compliance/audit_logger.py` (erweitert: hash-verkettet) |
| Eval-Dataset-Form (`positive/out_of_scope/...`) | `local-rag-rbac/eval_dataset.json`, `judge.py` | `evals/golden_set.jsonl`, `evals/run_eval.py` |
| LDAP/OIDC -> access_group-Mapping | `local-rag-rbac/iam.py` | konzeptionell in `rag_adapter` (groups-Kanal) |
| CI-Workflow-Pattern (Gate = Exit-Code, `permissions: contents: read`) | `devsecops-showcase/.github/workflows/security-scan.yml` | `.github/workflows/*.yml` |
| Secret-Scan-Setup | `devsecops-showcase/.pre-commit-config.yaml`, `.gitleaks.toml` | analog uebernommen |

## 2. Datenfluss

```
RAG-Anfrage
   │  (MockBackend / SiblingRepoBackend)
   ▼
RetrievalRecord {status, scores[], grounded, sources[], chunk_ids[]}
   │
   ├─► monitoring.metrics.compute_window_metrics()  -> WindowMetrics
   │
   ├─► monitoring.drift_monitor.evaluate_records()
   │       je Metrik: OPEN/DEGRADED/CLOSED (+ Hysterese)
   │       overall = worst-of
   │
   ├─► monitoring.gate_bridge.write_gate_state()
   │       -> runtime/gate_state.json  (HMAC-signiert, hash-verkettet)
   │
   ├─► compliance.pmm_reporter   (Zeitreihe aus metrics.sqlite)
   └─► compliance.audit_logger   (jedes gate_change / incident / human_override)
```

## 3. Gate-Contract (Hermes-Anbindung)

`runtime/gate_state.json` folgt:

```json
{
  "contract": "hermes-governance/gate-state",
  "version": "1.0",
  "gate": "rag-drift",
  "state": "OPEN | DEGRADED | CLOSED | ERROR | BASELINE",
  "action_authorized": true,
  "hard_block": false,
  "reason": "...",
  "metrics": [ ... ],
  "sequence": 3,
  "prev_hash": "...",
  "updated_at_utc": "...",
  "signature": "hmac-sha256:...",
  "hash": "..."
}
```

- **Signatur**: HMAC-SHA256 ueber die kanonische JSON der Basis-Felder
  (Schluessel lokal in `runtime/gate.key`).
- **Verkettung**: `hash = sha256(canonical(base + signature))`,
  `prev_hash` zeigt auf den vorherigen Contract -> Manipulation wird erkannt.
- **Hermes-Verhalten**: `hermes_should_block()` ist fail-closed - **nur `OPEN`
  autorisiert**; `CLOSED`, `ERROR`, `DEGRADED`, `BASELINE` und unbekannte
  Zustaende blockieren.
- **Historie**: jeder Contract wird zusaetzlich an `gate_history.jsonl`
  angehaengt; `verify_history()` prueft die *vollstaendige* Kette
  (prev_hash-Verkettung + Signaturen), nicht nur den letzten Stand.

## 4. Zustandslogik & Hysterese

- Schwellen aus `config/thresholds.yaml` (pro Metrik `warn`, `critical`, `direction`).
- Kritischer Schwellwert -> **CLOSED** (Gate springt messbar zu).
- Hysterese: Befindet sich eine Metrik bereits in `DEGRADED`/`CLOSED`, muss sie
  die Schwelle um `recovery_margin` ueberschreiten, um zurueckzuspringen.
- Optionale Untergrenze (`warn_low`/`critical_low`) faengt einen *unerwarteten
  Abfall* der Ablehnungsrate (Halluzinationsrisiko); nur sinnvoll, wenn
  Ablehnungen im Betrieb erwartbar sind.

## 5. Incident-Kette (Modul 3)

`sim_001_drift_incident` durchlaeuft:
1. Injektion degradierter Daten,
2. Monitoring -> `CLOSED` (Contract aktualisiert),
3. `INC-001` + Triage (Art. 73) + Runbook-Verknuepfung,
4. menschlicher Gate-Reset (begruendet, Audit-Eintrag),
5. Postmortem + neuer Regressionstest im Golden Set.

## 6. Grenzen (ehrlich)

- Der Gate-Contract ist eine Datei-basierte Bruecke, kein laufender Dienst; das
  Hermes-System liest sie vor der Aktion.
- Fixtures ersetzen echte Modelle; ein produktiver Betrieb muss
  `SiblingRepoBackend` gegen einen indizierten Store fahren und die Baseline
  aus einem echten Lauf erneuern.
- Die EU-AI-Act-Zuordnung ist technisch, keine Rechtsberatung.