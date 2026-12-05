"""Regulatory Official: dashboard, stakeholders, requirements & rules, review, extensions, reports."""
import secrets
from datetime import datetime, timedelta

from flask import (Blueprint, Response, current_app, flash, redirect, render_template, request,
                   url_for)
from flask_login import current_user

from extensions import db
from models import (CATEGORIES, COMPLIANT, FREQUENCIES, NON_COMPLIANT, PENDING, ROLE_OFFICIAL,
                    ROLE_STAKEHOLDER, ComplianceRecord, ExtensionRequest, Notification, Requirement,
                    Role, Stakeholder, Submission, User)
from services import audit, compliance
from services import dashboard as dash
from services import reports as rpt
from services.notifications import notify
from services.rules import build_rule_config, config_to_text
from utils import now, role_required

bp = Blueprint("official", __name__, url_prefix="/official")
official_only = role_required(ROLE_OFFICIAL)


def _export_args() -> dict:
    """Current filters as a dict, without 'type'/'format', for building export links."""
    return {k: v for k, v in request.args.items() if k not in ("type", "format") and v}


# ------------------------------------------------------------------ dashboard
@bp.route("/dashboard")
@official_only
def dashboard():
    filters = dash.parse_filters(request.args)
    return render_template("official/dashboard.html", d=dash.official_dashboard(filters), f=filters, qs=_export_args())



@bp.route("/recompute", methods=["POST"])
@official_only
def recompute():
    counts = compliance.run_sweep()
    audit.log("COMPLIANCE_SWEEP", str(counts))
    db.session.commit()
    flash("Compliance statuses recomputed for all active requirements.", "success")
    return redirect(url_for("official.dashboard"))


# --------------------------------------------------------------- stakeholders
@bp.route("/stakeholders", methods=["GET", "POST"])
@official_only
def stakeholders():
    if request.method == "POST":
        f = request.form
        name, reg_no, email = f.get("name", "").strip(), f.get("reg_no", "").strip(), f.get("email", "").strip().lower()
        if not (name and reg_no and "@" in email) or f.get("category") not in CATEGORIES:
            flash("Name, registration number, category and a valid e-mail are required.", "error")
        elif Stakeholder.query.filter_by(reg_no=reg_no).first() or User.query.filter_by(username=email).first():
            flash("A stakeholder with this registration number or e-mail already exists.", "error")
        else:
            temp = secrets.token_urlsafe(9)
            user = User(name=f.get("contact_person") or name, username=email,
                        role=Role.query.filter_by(name=ROLE_STAKEHOLDER).first())
            user.set_password(temp)
            db.session.add(user)
            db.session.flush()
            db.session.add(Stakeholder(user_id=user.id, name=name, reg_no=reg_no, category=f["category"],
                                       region=f.get("region"), contact_person=f.get("contact_person"),
                                       email=email, mobile=f.get("mobile"), address=f.get("address")))
            audit.log("STAKEHOLDER_ADDED", f"{reg_no} {name}")
            db.session.commit()
            flash(f"Stakeholder registered. Login: {email} / temporary password (shown once): {temp}", "success")
        return redirect(url_for("official.stakeholders"))
    return render_template("official/stakeholders.html",
                           items=Stakeholder.query.order_by(Stakeholder.name).all(), categories=CATEGORIES)


# --------------------------------------------------------------- requirements
def _save_requirement(req: Requirement) -> bool:
    """Shared by add & edit. Returns True on success (flashes the error otherwise)."""
    f = request.form
    try:
        rules = build_rule_config(f.get("mandatory", ""), f.get("types", ""), f.get("ranges", ""), f.get("allowed", ""))
        due = datetime.strptime(f["due_date"], "%Y-%m-%d").replace(hour=23, minute=59) if f.get("due_date") else None
    except (ValueError, KeyError) as exc:
        flash(str(exc) if str(exc) and "time data" not in str(exc) else "Enter the due date as YYYY-MM-DD.", "error")
        return False
    if not f.get("code", "").strip() or not f.get("title", "").strip():
        flash("Requirement code and title are required.", "error")
        return False
    clash = Requirement.query.filter(Requirement.code == f["code"].strip(), Requirement.id != (req.id or 0)).first()
    if clash:
        flash("Another requirement already uses this code.", "error")
        return False
    req.code, req.title = f["code"].strip(), f["title"].strip()
    req.applicable_category = ",".join(f.getlist("categories")) or "All"
    req.frequency, req.due_date, req.period_label = f.get("frequency"), due, f.get("period_label", "").strip()
    req.description, req.data_format = f.get("description"), f.get("data_format") or "Excel/CSV/JSON"
    req.rules = rules
    return True


@bp.route("/requirements", methods=["GET", "POST"])
@official_only
def requirements():
    if request.method == "POST":
        req = Requirement()
        if _save_requirement(req):
            db.session.add(req)
            audit.log("REQUIREMENT_ADDED", req.code)
            db.session.commit()
            flash(f"Requirement {req.code} added.", "success")
        return redirect(url_for("official.requirements"))
    show = request.args.get("show", "Active")
    q = Requirement.query
    if show in ("Active", "Archived"):
        q = q.filter_by(status=show)
    return render_template("official/requirements.html", items=q.order_by(Requirement.code).all(), show=show,
                           categories=CATEGORIES, frequencies=FREQUENCIES, req=None, form=config_to_text({}))


@bp.route("/requirements/<int:req_id>/edit", methods=["GET", "POST"])
@official_only
def edit_requirement(req_id):
    req = db.get_or_404(Requirement, req_id)
    if request.method == "POST":
        if _save_requirement(req):
            audit.log("REQUIREMENT_UPDATED", f"{req.code} (rules/details changed)")
            db.session.commit()
            flash(f"Requirement {req.code} updated. New rules apply to later submissions.", "success")
            return redirect(url_for("official.requirements"))
    return render_template("official/requirements.html", items=[], show="Active", categories=CATEGORIES,
                           frequencies=FREQUENCIES, req=req, form=config_to_text(req.rules))


@bp.route("/requirements/<int:req_id>/archive", methods=["POST"])
@official_only
def archive_requirement(req_id):
    """Archive or undo. Archived requirements leave new evaluation but stay in history."""
    req = db.get_or_404(Requirement, req_id)
    req.status = "Active" if req.status == "Archived" else "Archived"
    audit.log("REQUIREMENT_STATUS", f"{req.code} -> {req.status}")
    db.session.commit()
    flash(f"{req.code} is now {req.status}.", "success")
    return redirect(url_for("official.requirements", show="Active" if req.status == "Archived" else "Archived"))


# --------------------------------------------------------------------- review
@bp.route("/review", methods=["GET", "POST"])
@official_only
def review():
    if request.method == "POST":
        ids = [int(i) for i in request.form.getlist("ids") if i.isdigit()]
        action, remarks = request.form.get("action"), request.form.get("remarks", "").strip()[:255]
        if not ids or action not in ("accept", "return", "noncompliant"):
            flash("Select at least one submission and an action.", "error")
        elif action == "return" and not remarks:
            flash("Add remarks so the stakeholder knows what to correct.", "error")
        else:
            for sub in Submission.query.filter(Submission.id.in_(ids)).all():
                if action == "accept":
                    sub.status, sub.remarks = "Accepted", remarks or None
                    rec = compliance.set_manual_status(sub, COMPLIANT, "Accepted by official")
                elif action == "return":
                    sub.status, sub.remarks = "Returned", remarks
                    rec = compliance.set_manual_status(sub, PENDING, "Returned by the official for correction")
                else:
                    sub.status, sub.remarks = "Submitted", remarks or None
                    rec = compliance.set_manual_status(sub, NON_COMPLIANT, "Marked non-compliant by official")
                if sub.stakeholder.user_id:
                    notify(sub.stakeholder.user_id, "Status change",
                           f"{sub.requirement.code} ({sub.period}) is now {rec.status}."
                           + (f" Remarks: {remarks}" if remarks else ""))
                audit.log(f"REVIEW_{action.upper()}", f"submission {sub.id} -> {rec.status}")
            db.session.commit()
            flash(f"{len(ids)} submission(s) updated.", "success")
        return redirect(url_for("official.review", stakeholder_id=request.form.get("stakeholder_id", "")))

    sid = request.args.get("stakeholder_id", type=int)
    subs = (Submission.query.filter_by(stakeholder_id=sid).order_by(Submission.submitted_at.desc()).all()
            if sid else [])
    status_of = {r.submission_id: r for r in ComplianceRecord.query.filter(
        ComplianceRecord.submission_id.in_([s.id for s in subs] or [0]))}
    return render_template("official/review.html", subs=subs, sid=sid, status_of=status_of,
                           stakeholders=Stakeholder.query.order_by(Stakeholder.name).all())


# ----------------------------------------------------------------- extensions
@bp.route("/extensions", methods=["GET", "POST"])
@official_only
def extensions():
    if request.method == "POST":
        ids = [int(i) for i in request.form.getlist("ids") if i.isdigit()]
        action = request.form.get("action")
        for ext in ExtensionRequest.query.filter(ExtensionRequest.id.in_(ids), ExtensionRequest.status == "Requested"):
            if action == "approve":
                if ext.requirement.status != "Active":
                    flash(f"{ext.requirement.code} is archived; request skipped.", "error")
                    continue
                base = compliance.effective_due_date(ext.requirement, ext.stakeholder_id)
                ext.new_due_date = base + timedelta(days=current_app.config["EXTENSION_DAYS"])
                ext.status = "Approved"
            else:
                ext.status = "Rejected"
            if ext.stakeholder.user_id:
                notify(ext.stakeholder.user_id, "Extension",
                       f"Extension for {ext.requirement.code} {ext.status.lower()}"
                       + (f"; new due date {ext.new_due_date:%d %b %Y}." if ext.new_due_date else "."))
            audit.log(f"EXTENSION_{ext.status.upper()}", f"{ext.stakeholder.reg_no} {ext.requirement.code}")
        db.session.commit()
        compliance.run_sweep()          # a new due date may change statuses straight away
        return redirect(url_for("official.extensions"))
    return render_template("official/extensions.html",
                           pending=ExtensionRequest.query.filter_by(status="Requested").all(),
                           history=ExtensionRequest.query.filter(ExtensionRequest.status != "Requested")
                           .order_by(ExtensionRequest.id.desc()).limit(20).all())


# -------------------------------------------------------------------- reports
def _filter_note(filters):
    parts = []
    if filters["stakeholder_id"]:
        parts.append(f"Stakeholder: {db.session.get(Stakeholder, filters['stakeholder_id']).name}")
    if filters["requirement_id"]:
        parts.append(f"Requirement: {db.session.get(Requirement, filters['requirement_id']).code}")
    if filters["date_from"] or filters["date_to"]:
        parts.append(f"Period: {filters['date_from'] and filters['date_from']:%d %b %Y} to "
                     f"{filters['date_to'] and filters['date_to']:%d %b %Y}".replace("None", "..."))
    return "; ".join(parts)


@bp.route("/reports")
@official_only
def reports():
    filters = dash.parse_filters(request.args)
    kind = request.args.get("type", "compliance")
    kind = kind if kind in rpt.REPORTS else "compliance"
    title, headers, rows = rpt.REPORTS[kind](filters)
    return render_template("official/reports.html", kind=kind, title=title, headers=headers, rows=rows[:200],
                           total=len(rows), f=filters, labels=rpt.REPORT_LABELS, qs=_export_args(),
                           stakeholders=Stakeholder.query.order_by(Stakeholder.name).all(),
                           requirements=Requirement.query.order_by(Requirement.code).all())



@bp.route("/reports/export")
@official_only
def export_report():
    filters = dash.parse_filters(request.args)
    kind = request.args.get("type", "compliance")
    if kind not in rpt.REPORTS:
        kind = "compliance"
    title, headers, rows = rpt.REPORTS[kind](filters)
    fmt = request.args.get("format", "pdf")
    audit.log("REPORT_EXPORT", f"{kind} as {fmt}")
    db.session.commit()
    stamp = now().strftime("%Y%m%d_%H%M")
    if fmt == "xlsx":
        return Response(rpt.to_excel(title, headers, rows),
                        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f"attachment; filename={kind}_{stamp}.xlsx"})
    return Response(rpt.to_pdf(title, headers, rows, _filter_note(filters)), mimetype="application/pdf",
                    headers={"Content-Disposition": f"attachment; filename={kind}_{stamp}.pdf"})
