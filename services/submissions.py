"""Shared pipeline used by the portal form, file upload AND the REST API:
validate -> store submission + validation result -> run rule engine -> notify -> audit."""
import json
import uuid
from pathlib import Path

from flask import current_app

from extensions import db
from models import Requirement, Stakeholder, Submission, ValidationResult
from services import audit, compliance
from services.notifications import notify_officials
from services.validation import validate_dataframe


def save_upload(data: bytes, original_name: str) -> str:
    """Store the file under a random server-side name (never trust the client's filename)."""
    ext = original_name.rsplit(".", 1)[-1].lower()
    folder = Path(current_app.config["UPLOAD_FOLDER"])
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}.{ext}"
    (folder / name).write_bytes(data)
    return name


def process_submission(stakeholder: Stakeholder, requirement: Requirement, period: str, mode: str,
                       df, file_name: str = None, original_filename: str = None,
                       records: list = None, submitted_at=None) -> tuple:
    """Returns (submission, ValidationSummary, ComplianceRecord)."""
    summary = validate_dataframe(df, requirement.rules, current_app.config["MAX_ISSUES_SHOWN"])

    # A new submission for the same requirement/period after a return counts as a resubmission
    previous = (Submission.query.filter_by(stakeholder_id=stakeholder.id, requirement_id=requirement.id,
                                           period=period).order_by(Submission.id.desc()).first())
    status = "Resubmitted" if previous and previous.status == "Returned" else "Submitted"

    sub = Submission(stakeholder_id=stakeholder.id, requirement_id=requirement.id, period=period,
                     mode=mode, file_path=file_name, original_filename=original_filename,
                     payload=json.dumps(records) if records else None, status=status)
    if submitted_at:
        sub.submitted_at = submitted_at
    sub.validation = ValidationResult(
        records_read=summary.records_read, missing_fields=summary.missing_fields,
        format_errors=summary.format_errors, details=json.dumps(summary.issues))
    db.session.add(sub)
    db.session.flush()                                   # get sub.id

    rec = compliance.evaluate_submission(sub, current_time=submitted_at)
    audit.log("SUBMISSION", f"{stakeholder.reg_no} {requirement.code} {period} via {mode} -> {rec.status}")
    notify_officials("Status change",
                     f"New {mode} submission from {stakeholder.name} for {requirement.code}: {rec.status}.")
    db.session.commit()
    return sub, summary, rec
