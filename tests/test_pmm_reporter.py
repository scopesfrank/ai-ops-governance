from __future__ import annotations

from compliance.pmm_reporter import build_report
from monitoring.drift_monitor import DriftMonitor
from core.models import AnswerStatus, RetrievalRecord


def test_pmm_report_generated(tmp_path):
    db = tmp_path / "metrics.sqlite"
    monitor = DriftMonitor(db_path=db, gate_path=tmp_path / "g.json", key_path=tmp_path / "k.key")
    for _ in range(12):
        monitor.add_record(RetrievalRecord(query="q", status=AnswerStatus.ANSWERED, scores=[0.9], grounded=True))
    monitor.evaluate()

    audit = tmp_path / "audit.jsonl"
    audit.write_text("", encoding="utf-8")
    incidents = tmp_path / "incidents"
    incidents.mkdir()
    out = tmp_path / "reports"

    target = build_report(db_path=db, audit_path=audit, incidents_dir=incidents, out_dir=out)
    assert target.exists()
    text = target.read_text(encoding="utf-8")
    assert "Post-Market-Monitoring-Bericht" in text
    assert "retrieval_similarity" in text


def test_pmm_report_uses_reference_incident_when_no_files(tmp_path):
    audit = tmp_path / "audit.jsonl"
    audit.write_text("", encoding="utf-8")
    out = tmp_path / "reports"

    # Kein incidents-Verzeichnis (wie in CI nach frischem Checkout).
    target = build_report(db_path=tmp_path / "fehlt.sqlite", audit_path=audit,
                          incidents_dir=tmp_path / "gibtesnicht", out_dir=out)
    text = target.read_text(encoding="utf-8")
    assert "- INC-001 [SEV-2] Retrieval-Drift - Gate CLOSED - Status: investigating" in text


def test_pmm_report_reads_real_incident_files_and_falls_back_only_when_empty(tmp_path):
    import json

    audit = tmp_path / "audit.jsonl"
    audit.write_text("", encoding="utf-8")
    incidents = tmp_path / "incidents"
    incidents.mkdir()
    (incidents / "INC-777.json").write_text(
        json.dumps({"id": "INC-777", "severity": "SEV-3", "title": "Testfall", "status": "closed"}),
        encoding="utf-8",
    )
    out = tmp_path / "reports"
    target = build_report(db_path=tmp_path / "fehlt.sqlite", audit_path=audit,
                          incidents_dir=incidents, out_dir=out)
    text = target.read_text(encoding="utf-8")
    assert "INC-777" in text
    assert "INC-001" not in text
