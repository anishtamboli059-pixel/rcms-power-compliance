from datetime import datetime, timedelta

from services.compliance import classify

DUE = datetime(2026, 10, 31, 23, 59)
BEFORE, AFTER = DUE - timedelta(days=2), DUE + timedelta(days=2)


def test_valid_on_time_is_compliant():
    assert classify(True, True, BEFORE, DUE, BEFORE)[0] == "Compliant"


def test_valid_but_late_is_non_compliant():
    assert classify(True, True, AFTER, DUE, AFTER)[0] == "Non-Compliant"


def test_invalid_before_due_is_pending_then_flips_after_due():
    assert classify(True, False, BEFORE, DUE, BEFORE)[0] == "Pending"
    assert classify(True, False, BEFORE, DUE, AFTER)[0] == "Non-Compliant"


def test_no_submission():
    assert classify(False, False, None, DUE, BEFORE)[0] == "Pending"
    assert classify(False, False, None, DUE, AFTER)[0] == "Non-Compliant"


def test_returned_is_pending():
    assert classify(True, True, BEFORE, DUE, BEFORE, returned=True)[0] == "Pending"


def test_later_invalid_upload_does_not_uncomply(client, app):
    """Regression: a stray bad submission after a valid on-time one must not downgrade Compliant."""
    import pandas as pd
    from models import ComplianceRecord, Requirement, Stakeholder
    from services.submissions import process_submission
    sh = Stakeholder.query.filter_by(reg_no="GEN-0001").first()
    req = Requirement.query.filter_by(code="CEA-GEN-M").first()
    assert ComplianceRecord.query.filter_by(stakeholder_id=sh.id, requirement_id=req.id).first().status == "Compliant"
    bad = pd.DataFrame([{"plant_id": "", "month": "x", "fuel_type": "Nuclear", "generation_mwh": "abc"}])
    _, summary, rec = process_submission(sh, req, req.period_label, "Portal", bad)
    assert not summary.is_valid and rec.status == "Compliant"
