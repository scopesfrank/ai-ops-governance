from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from compliance.incident_triage import is_reportable, triage

OCCURRED = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)


def test_sev1_ten_days_reportable():
    res = triage("SEV-1", ["retrieval_collapse"], occurred_at=OCCURRED)
    assert res["reportable"] is True
    assert res["deadline_days"] == 10
    assert res["filing_deadline"].startswith("2026-12-11")


def test_sev2_two_days():
    res = triage("SEV-2", ["gate_closed"], occurred_at=OCCURRED)
    assert res["deadline_days"] == 2
    assert res["filing_deadline"].startswith("2026-12-03")


def test_sev3_not_reportable_but_documented():
    res = triage("SEV-3", ["groundedness_drop"], occurred_at=OCCURRED)
    assert res["reportable"] is False
    assert "nicht meldepflichtig" in res["draft"]
    assert is_reportable("SEV-3") is False


def test_unknown_severity():
    with pytest.raises(ValueError):
        triage("SEV-9", [])


def test_draft_is_prefilled():
    res = triage("SEV-2", ["gate_closed", "retrieval_drift"], occurred_at=OCCURRED,
                 description="Drift erkannt", incident_id="INC-001")
    assert "Art. 73" in res["draft"]
    assert "INC-001" in res["draft"]
    assert "Drift erkannt" in res["draft"]


def test_offset_string_normalized_to_utc():
    # 10:00+02:00 entspricht 08:00Z, nicht 10:00Z.
    res = triage("SEV-2", ["gate_closed"], occurred_at="2026-01-01T10:00:00+02:00")
    assert res["occurred_at"] == "2026-01-01T08:00:00Z"
    assert res["filing_deadline"] == "2026-01-03T08:00:00Z"
    assert "2026-01-01T08:00:00Z" in res["draft"]
    assert "2026-01-01T10:00:00Z" not in res["draft"]


def test_offset_datetime_normalized_to_utc():
    tz_plus2 = timezone(timedelta(hours=2))
    res = triage("SEV-1", ["retrieval_collapse"],
                 occurred_at=datetime(2026, 1, 1, 10, 0, tzinfo=tz_plus2))
    assert res["occurred_at"] == "2026-01-01T08:00:00Z"
    assert res["filing_deadline"] == "2026-01-11T08:00:00Z"


def test_negative_offset_normalized_to_utc():
    res = triage("SEV-3", ["groundedness_drop"], occurred_at="2026-01-01T22:00:00-05:00")
    assert res["occurred_at"] == "2026-01-02T03:00:00Z"