"""Art. 73 EU AI Act - Meldelogik fuer schwerwiegende Vorfälle.

Prueft die Meldepflicht anhand ``config/ai_act_rules.yaml``, berechnet die
gesetzliche Frist (10 Tage bei Tod, 2 Tage bei weitverbreiteter
Grundrechtsverletzung/kritischer Infrastruktur, 15 Tage allgemein) und erzeugt einen
vorausgefuellten Meldeentwurf (Markdown).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from core.config import AiActRule, load_ai_act_rules


def rules_by_severity() -> dict[str, AiActRule]:
    return {r.severity: r for r in load_ai_act_rules().rules}


def rule_for(severity: str) -> AiActRule:
    rule = rules_by_severity().get(severity)
    if rule is None:
        raise ValueError(f"unbekannter Schweregrad: {severity!r}")
    return rule


def is_reportable(severity: str) -> bool:
    return rule_for(severity).reportable


def triage(
    severity: str,
    triggers: list[str],
    occurred_at: str | datetime | None = None,
    description: str = "",
    incident_id: str | None = None,
    affected_system: str = "local-rag-rbac (RAG-Assistent)",
) -> dict[str, Any]:
    """Erzeugt den Triage-Datensatz inkl. Frist und Meldeentwurf."""
    rule = rule_for(severity)
    if isinstance(occurred_at, str):
        occurred = datetime.fromisoformat(occurred_at)
    elif isinstance(occurred_at, datetime):
        occurred = occurred_at
    else:
        occurred = datetime.now(timezone.utc)
    if occurred.tzinfo is None:
        occurred = occurred.replace(tzinfo=timezone.utc)
    # Zeitzonen-Offsets (z. B. +02:00) nach UTC normalisieren, bevor "Z"
    # formatiert wird; sonst steht die lokale Uhrzeit faelschlich als UTC da.
    occurred = occurred.astimezone(timezone.utc)
    deadline = occurred + timedelta(days=rule.deadline_days)

    draft = _render_draft(rule, triggers, occurred, deadline, description, incident_id, affected_system)
    return {
        "rule_id": rule.id,
        "severity": severity,
        "reportable": rule.reportable,
        "deadline_days": rule.deadline_days,
        "occurred_at": occurred.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "filing_deadline": deadline.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "triggers": list(triggers),
        "incident_id": incident_id,
        "draft": draft,
    }


def _render_draft(rule, triggers, occurred, deadline, description, incident_id, system) -> str:
    status = "MELDEPFLICHTIG" if rule.reportable else "nicht meldepflichtig (dokumentieren)"
    return (
        f"# Meldeentwurf Art. 73 EU AI Act - {rule.severity}\n\n"
        f"- **Regel:** {rule.id} - {rule.title}\n"
        f"- **Betroffenes System:** {system}\n"
        f"- **Incident-ID:** {incident_id or '(offen)'}\n"
        f"- **Status:** {status}\n"
        f"- **Zeitpunkt des Vorfalls:** {occurred.strftime('%Y-%m-%dT%H:%M:%SZ')}\n"
        f"- **Gesetzliche Frist:** {rule.deadline_days} Tage -> **{deadline.strftime('%Y-%m-%dT%H:%M:%SZ')}**\n"
        f"- **Ausloeser:** {', '.join(triggers) or '(keine)'}\n\n"
        f"## Beschreibung\n{description or '(bitte ergaenzen)'}\n\n"
        "## Sofortmassnahmen\n- (bitte ergaenzen)\n\n"
        "## Nachweise\n- Verweis auf `runtime/logs/audit.jsonl` und `incidents/<ID>/`\n\n"
        "> Der Entwurf ist vorausgefuellt und muss von einer verantwortlichen Person "
        "fachlich geprueft und freigegeben werden.\n"
    )
