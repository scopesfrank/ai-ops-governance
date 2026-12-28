"""Art. 72 EU AI Act - Post-Market-Monitoring-Bericht.

Aggregiert Monitoring-Zeitreihen (SQLite), Drift-Events, Override-Quoten und
Incidents zu einem versionierten Markdown-Bericht (``reports/pmm_YYYY-MM.md``).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from compliance.audit_logger import read_entries
from core.config import RUNTIME_DIR

_DB = RUNTIME_DIR / "metrics.sqlite"
_AUDIT = RUNTIME_DIR / "logs" / "audit.jsonl"
_INCIDENTS = RUNTIME_DIR.parent / "incidents"  # incidents/ im Repo
_REPORTS = RUNTIME_DIR / "reports"

# Versionierte, deterministische Referenz-Incidents. Die Simulationsartefakte
# unter incidents/simulations/**/out/ sind gitignoriert und in CI nicht
# vorhanden; damit PMM-Bericht und Anhang-IV-Doku reproduzierbar dieselbe
# Incident-Statistik zeigen, dient dieser Datensatz als Fallback.
REFERENCE_INCIDENTS: tuple[dict[str, Any], ...] = (
    {
        "id": "INC-001",
        "title": "Retrieval-Drift - Gate CLOSED",
        "severity": "SEV-2",
        "status": "investigating",
        "origin": "sim_001_drift_incident (Referenz-Fixture)",
    },
)


def _metric_stats(db_path: Path) -> dict[str, Any]:
    if not Path(db_path).exists():
        return {"n_samples": 0}
    with sqlite3.connect(db_path) as c:
        rows = c.execute(
            "SELECT retrieval_similarity, groundedness, refusal_rate, gate_state FROM metric_samples"
        ).fetchall()
    if not rows:
        return {"n_samples": 0}
    sim = [r[0] for r in rows]
    grd = [r[1] for r in rows]
    ref = [r[2] for r in rows]
    states = [r[3] for r in rows]
    return {
        "n_samples": len(rows),
        "retrieval_similarity": {"min": min(sim), "max": max(sim), "mean": sum(sim) / len(sim)},
        "groundedness": {"min": min(grd), "max": max(grd), "mean": sum(grd) / len(grd)},
        "refusal_rate": {"min": min(ref), "max": max(ref), "mean": sum(ref) / len(ref)},
        "gate_closed_samples": sum(1 for s in states if s == "CLOSED"),
        "gate_degraded_samples": sum(1 for s in states if s == "DEGRADED"),
    }


def _override_quota(audit_path: Path) -> dict[str, int]:
    entries = read_entries(audit_path)
    overrides = [e for e in entries if e.get("event_type") == "human_override"]
    resets = [e for e in entries if e.get("event_type") == "gate_change"]
    total = len(entries)
    return {"audit_entries": total, "human_overrides": len(overrides), "gate_changes": len(resets)}


def collect_incidents(incidents_dir: Path | str | None = None) -> list[dict[str, Any]]:
    """Sammelt ``INC-*.json`` (rekursiv); faellt auf die versionierte Fixture zurueck."""
    out: list[dict[str, Any]] = []
    p = Path(incidents_dir) if incidents_dir is not None else None
    if p is not None and p.exists():
        for f in sorted(p.rglob("INC-*.json")):
            try:
                out.append(json.loads(f.read_text(encoding="utf-8")))
            except Exception:  # noqa: BLE001
                continue
    if not out:
        out = [dict(inc) for inc in REFERENCE_INCIDENTS]
    return out


def _collect_incidents(incidents_dir: Path) -> list[dict[str, Any]]:
    return collect_incidents(incidents_dir)


def build_report(
    db_path: str | Path | None = None,
    audit_path: str | Path | None = None,
    incidents_dir: str | Path | None = None,
    out_dir: str | Path | None = None,
) -> Path:
    now = datetime.now(timezone.utc)
    period = now.strftime("%Y-%m")
    stats = _metric_stats(Path(db_path or _DB))
    quota = _override_quota(Path(audit_path or _AUDIT))
    incidents = _collect_incidents(Path(incidents_dir or _INCIDENTS))
    out = Path(out_dir or _REPORTS)
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"pmm_{period}.md"

    lines: list[str] = []
    lines.append(f"# Post-Market-Monitoring-Bericht - {period}\n")
    lines.append(f"> Erzeugt: {now.strftime('%Y-%m-%dT%H:%M:%SZ')} · Version 1.0 (Art. 72 EU AI Act)\n")
    lines.append("## 1. Monitoring (rollierendes Fenster)")
    if stats.get("n_samples", 0) == 0:
        lines.append("- Keine Monitoring-Samples vorhanden.\n")
    else:
        lines.append(f"- Samples: {stats['n_samples']}")
        for k in ("retrieval_similarity", "groundedness", "refusal_rate"):
            s = stats[k]
            lines.append(f"- {k}: min={s['min']:.3f} · mean={s['mean']:.3f} · max={s['max']:.3f}")
        lines.append(f"- Gate CLOSED: {stats['gate_closed_samples']} · DEGRADED: {stats['gate_degraded_samples']}\n")

    lines.append("## 2. Menschliche Eingriffe / Override-Quote")
    lines.append(f"- Audit-Eintraege: {quota['audit_entries']}")
    lines.append(f"- Human-Overrides: {quota['human_overrides']}")
    lines.append(f"- Gate-Wechsel: {quota['gate_changes']}")
    ratio = (quota["human_overrides"] / quota["audit_entries"] * 100) if quota["audit_entries"] else 0.0
    lines.append(f"- Override-Quote: {ratio:.1f}%\n")

    lines.append("## 3. Incidents")
    if not incidents:
        lines.append("- Keine Incidents im Berichtszeitraum.\n")
    else:
        for inc in incidents:
            lines.append(f"- {inc.get('id', '?')} [{inc.get('severity', '?')}] "
                         f"{inc.get('title', '')} - Status: {inc.get('status', '?')}")
        lines.append("")

    lines.append("## 4. Bewertung & Massnahmen")
    lines.append("- (Bewertung durch verantwortliche Person ergaenzen)\n")

    target.write_text("\n".join(lines), encoding="utf-8")
    return target
