"""MODULE 3 - Compliance rule engine.

classify() is a pure function that implements the SRS table:

  Compliant      all mandatory fields valid AND submitted on/before the due date
  Pending        not yet due, under review, or returned for correction
  Non-Compliant  due date passed without a valid submission, or rule checks failed and
                 were not corrected

evaluate_submission() applies it to one submission; run_sweep() re-evaluates everyone
(this is what the daily/weekly scheduled job calls, so overdue items flip automatically).
"""
from datetime import timedelta

from models import (COMPLIANT, NON_COMPLIANT, PENDING, ComplianceRecord, ExtensionRequest,
                    Requirement, Stakeholder, Submission)
from extensions import db
from utils import now as _now


def classify(has_submission: bool, is_valid: bool, submitted_at, due_date, current_time,
             returned: bool = False):
    """Return (status, reason). Pure logic - no database access."""
    if due_date is None:
        return PENDING, "No due date configured for this requirement"
    if has_submission and returned:
        return PENDING, "Returned by the official for correction"
    if not has_submission:
        if current_time > due_date:
            return NON_COMPLIANT, "Due date passed without a submission"
        return PENDING, "Awaiting submission (not yet due)"
    if is_valid:
        if submitted_at <= due_date:
            return COMPLIANT, "All mandatory fields valid; submitted on time"
        return NON_COMPLIANT, "Valid data, but submitted after the due date"
    if current_time > due_date:
        return NON_COMPLIANT, "Rule checks failed and were not corrected by the due date"
    return PENDING, "Validation errors found - correct and resubmit before the due date"


def effective_due_date(requirement: Requirement, stakeholder_id: int):
    """Requirement due date, or the latest approved extension for this stakeholder."""
    ext = (ExtensionRequest.query
           .filter_by(stakeholder_id=stakeholder_id, requirement_id=requirement.id, status="Approved")
           .order_by(ExtensionRequest.new_due_date.desc()).first())
    if ext and ext.new_due_date and requirement.due_date and ext.new_due_date > requirement.due_date:
        return ext.new_due_date
    return requirement.due_date


def best_submission(stakeholder_id, requirement_id, period, due_date):
    """Which submission represents this period?
    - if the newest one was Returned by an official, that one (it needs correcting);
    - otherwise the newest valid on-time one, so a later stray bad upload cannot un-comply;
    - otherwise simply the newest."""
    subs = (Submission.query.filter_by(stakeholder_id=stakeholder_id, requirement_id=requirement_id, period=period)
            .order_by(Submission.submitted_at.desc(), Submission.id.desc()).all())
    if not subs:
        return None
    if subs[0].status == "Returned":
        return subs[0]
    for sub in subs:
        if sub.validation and sub.validation.is_valid and due_date and sub.submitted_at <= due_date:
            return sub
    return subs[0]


def _upsert_record(stakeholder_id, requirement_id, period, submission, status, reason, override=False):
    rec = ComplianceRecord.query.filter_by(
        stakeholder_id=stakeholder_id, requirement_id=requirement_id, period=period).first()
    if rec is None:
        rec = ComplianceRecord(stakeholder_id=stakeholder_id, requirement_id=requirement_id, period=period)
        db.session.add(rec)
    rec.submission_id = submission.id if submission else None
    rec.status, rec.reason, rec.manual_override = status, reason, override
    rec.evaluated_on = _now()
    return rec


def evaluate_submission(submission: Submission, current_time=None) -> ComplianceRecord:
    """Run the rule engine for the submission's period and store the result."""
    current_time = current_time or _now()
    due = effective_due_date(submission.requirement, submission.stakeholder_id)
    chosen = best_submission(submission.stakeholder_id, submission.requirement_id, submission.period, due) or submission
    valid = bool(chosen.validation and chosen.validation.is_valid)
    status, reason = classify(True, valid, chosen.submitted_at, due, current_time,
                              returned=(chosen.status == "Returned"))
    return _upsert_record(chosen.stakeholder_id, chosen.requirement_id, chosen.period, chosen, status, reason)


def set_manual_status(submission: Submission, status: str, reason: str) -> ComplianceRecord:
    """Official's decision (accept / return / mark non-compliant) overrides the engine
    until a new submission arrives."""
    return _upsert_record(submission.stakeholder_id, submission.requirement_id,
                          submission.period, submission, status, reason, override=True)


def run_sweep(current_time=None) -> dict:
    """Re-evaluate every active stakeholder x active requirement for its current period.
    Creates 'Pending'/'Non-Compliant' rows for requirements with no submission yet."""
    current_time = current_time or _now()
    counts = {PENDING: 0, COMPLIANT: 0, NON_COMPLIANT: 0}
    stakeholders = Stakeholder.query.filter_by(status="Active").all()
    requirements = Requirement.query.filter_by(status="Active").all()

    for req in requirements:
        if req.due_date is None:
            continue
        for sh in stakeholders:
            if not req.applies_to(sh.category):
                continue
            period = req.period_label
            due = effective_due_date(req, sh.id)
            sub = best_submission(sh.id, req.id, period, due)
            rec = ComplianceRecord.query.filter_by(
                stakeholder_id=sh.id, requirement_id=req.id, period=period).first()
            if rec and rec.manual_override:          # official's decision stands
                counts[rec.status] += 1
                continue
            if sub:
                valid = bool(sub.validation and sub.validation.is_valid)
                status, reason = classify(True, valid, sub.submitted_at, due, current_time,
                                          returned=(sub.status == "Returned"))
            else:
                status, reason = classify(False, False, None, due, current_time)
            _upsert_record(sh.id, req.id, period, sub, status, reason)
            counts[status] += 1
    db.session.commit()
    return counts
