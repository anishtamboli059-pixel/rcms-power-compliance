"""MODULE 4 - queries behind the official dashboard (status counts + chart data)."""
from datetime import datetime, timedelta

from flask import current_app
from sqlalchemy import func

from extensions import db
from models import (COMPLIANT, NON_COMPLIANT, PENDING, STATUSES, ComplianceRecord, ExtensionRequest,
                    Requirement, Stakeholder, Submission)
from utils import now


def parse_filters(args) -> dict:
    """Read stakeholder / requirement / due-date-range filters from a query string."""
    def _int(v):
        return int(v) if v and str(v).isdigit() else None

    def _date(v):
        try:
            return datetime.strptime(v, "%Y-%m-%d") if v else None
        except ValueError:
            return None
    return {"stakeholder_id": _int(args.get("stakeholder_id")),
            "requirement_id": _int(args.get("requirement_id")),
            "date_from": _date(args.get("date_from")),
            "date_to": _date(args.get("date_to"))}


def filtered_records(filters: dict, stakeholder_id=None):
    """Base query on ComplianceRecord joined to requirement + stakeholder, with filters applied.
    Archived requirements are excluded from new evaluation but kept in history views by callers."""
    q = (ComplianceRecord.query.join(Requirement, ComplianceRecord.requirement_id == Requirement.id)
         .join(Stakeholder, ComplianceRecord.stakeholder_id == Stakeholder.id))
    sid = stakeholder_id or filters.get("stakeholder_id")
    if sid:
        q = q.filter(ComplianceRecord.stakeholder_id == sid)
    if filters.get("requirement_id"):
        q = q.filter(ComplianceRecord.requirement_id == filters["requirement_id"])
    if filters.get("date_from"):
        q = q.filter(Requirement.due_date >= filters["date_from"])
    if filters.get("date_to"):
        q = q.filter(Requirement.due_date < filters["date_to"] + timedelta(days=1))
    return q


def _stacked(rows, label_index):
    """[(label, status, n), ...] -> {"labels": [...], "Compliant": [...], ...} for Chart.js."""
    labels = sorted({r[label_index] for r in rows})
    data = {s: [0] * len(labels) for s in STATUSES}
    for r in rows:
        data[r[label_index + 1]][labels.index(r[label_index])] = r[label_index + 2]
    return {"labels": labels, **data}


def official_dashboard(filters: dict) -> dict:
    base = filtered_records(filters)
    ids = base.with_entities(ComplianceRecord.id).subquery()

    counts = dict.fromkeys(STATUSES, 0)
    for status, n in (db.session.query(ComplianceRecord.status, func.count())
                      .filter(ComplianceRecord.id.in_(db.select(ids.c.id)))
                      .group_by(ComplianceRecord.status)):
        counts[status] = n
    total = sum(counts.values())

    by_req = (db.session.query(Requirement.code, ComplianceRecord.status, func.count())
              .join(ComplianceRecord, ComplianceRecord.requirement_id == Requirement.id)
              .filter(ComplianceRecord.id.in_(db.select(ids.c.id)))
              .group_by(Requirement.code, ComplianceRecord.status).all())
    by_cat = (db.session.query(Stakeholder.category, ComplianceRecord.status, func.count())
              .join(ComplianceRecord, ComplianceRecord.stakeholder_id == Stakeholder.id)
              .filter(ComplianceRecord.id.in_(db.select(ids.c.id)))
              .group_by(Stakeholder.category, ComplianceRecord.status).all())

    current = now()
    soon = current + timedelta(days=current_app.config["DUE_SOON_DAYS"])
    due_soon = (base.filter(ComplianceRecord.status == PENDING, Requirement.due_date >= current,
                            Requirement.due_date <= soon).order_by(Requirement.due_date).limit(8).all())
    recent_nc = (base.filter(ComplianceRecord.status == NON_COMPLIANT)
                 .order_by(ComplianceRecord.evaluated_on.desc()).limit(8).all())

    return {
        "counts": counts, "total": total,
        "pct": {s: (round(counts[s] * 100 / total, 1) if total else 0) for s in STATUSES},
        "by_requirement": _stacked(by_req, 0),
        "by_category": _stacked(by_cat, 0),
        "due_soon": due_soon, "recent_nc": recent_nc,
        "submissions_total": Submission.query.count(),
        "pending_extensions": ExtensionRequest.query.filter_by(status="Requested").count(),
        "stakeholders": Stakeholder.query.order_by(Stakeholder.name).all(),
        "requirements": Requirement.query.order_by(Requirement.code).all(),
    }
