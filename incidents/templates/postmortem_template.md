# Postmortem {{ incident_id }}

> **Blameless.** Fokus auf Systeme und Prozesse, nicht auf Personen.
> **Datum:** {{ date }} · **Verfasser:** {{ author }} · **Schweregrad:** {{ severity }}

## 1. Zusammenfassung
{{ summary }}

## 2. Auswirkung
{{ impact }}

## 3. Zeitlinie
{{ timeline }}

## 4. Ursachenanalyse (Wurzel)
{{ root_cause }}

## 5. Erkennung
{{ detection }}

## 6. Gegenmaßnahmen / Action Items
{{ action_items }}

## 7. PFLICHTFELD: neuer Regressionstest im Golden Set
- **Testfall-ID:** {{ new_regression_test.id }}
- **Frage:** {{ new_regression_test.query }}
- **Erwartung:** {{ new_regression_test.expectation }}
- **Status:** {% if new_regression_test.added %}aufgenommen in `evals/golden_set.jsonl`{% else %}in `out/golden_set.jsonl` (noch nicht uebernommen){% endif %}

> Ohne mindestens einen neuen Regressionstest gilt das Postmortem als unvollstaendig.

---
*Vorlage: `incidents/templates/postmortem_template.md`*
