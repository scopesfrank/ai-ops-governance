# Runbook rb_01 - Retrieval-Drift

**Schweregrad:** SEV-2 · **Ausloeser:** `retrieval_drift`, `gate_closed`
**Ziel:** Ursache der Retrieval-Qualitaetsverschlechterung beheben, Gate
begruendet wieder oeffnen.

## 0. Erkennen
- Monitoring meldet `retrieval_similarity < warn` oder das Gate steht auf `CLOSED`.
- Hermes liest `runtime/gate_state.json` (Contract `hermes-governance/gate-state`).

## 1. Diagnose (read-only)
1. `python cli.py monitor status` - aktuelles Fenster + Metriken.
2. `python cli.py gate check` - Gate-Contract lesen und Signatur pruefen.
3. Audit-Log pruefen: `runtime/logs/audit.jsonl` (letzte `gate_change`-Eintraege).
4. Retrieval-Stichprobe: welche Chunk-IDs liefern niedrige Scores? Quelle/Seite
   der betroffenen Chunks notieren.

## 2. Eindämmung
- Gate bleibt fuer schreibende/antwortende Pfade geschlossen (fail-closed).
- Hermes auf sicheren Fallback leiten (`BLOCKED_NO_EVIDENCE`-Antwort).
- Bei Injection-Verdacht: betroffene Chunks aus dem Index nehmen.

## 3. Behebung
- Ursache bestimmen: Embedding-Modell/Version, Chunking, kaputter Index,
  geaenderte Dokumente, Prompt-Drift.
- Reindex oder Rollback auf die letzte freigegebene Konfiguration
  (`config/model_manifest.yaml`, Baseline `evals/baseline_scores.json`).

## 4. Verifikation
- `python evals/run_eval.py` -> `EVAL=PASS` gegen Baseline.
- Monitoring-Fenster ueber mehrere Anfragen erneut bewerten (`monitor run`).

## 5. Gate-Freigabe (nur menschlich, begruendet)
```bash
python cli.py oversight reset-gate \
  --reason "Retrieval-Index neu aufgebaut; Eval gegen Baseline gruen" \
  --operator operator:frank
```
Setzt den Gate-Contract auf `OPEN` und schreibt einen Audit-Eintrag.

## 6. Nachbereitung
- Postmortem aus `incidents/templates/postmortem_template.md` erstellen.
- **Pflicht:** mindestens einen neuen Regressionstest ins `evals/golden_set.jsonl`
  aufnehmen (siehe Postmortem-Feld).
