"""Stakeholder: submit data (portal form / file upload), validate first, resubmit, extensions, reports."""
from datetime import timedelta

from flask import Blueprint, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user

from extensions import db
from models import (PENDING, ROLE_STAKEHOLDER, STATUSES, ComplianceRecord, ExtensionRequest, Requirement,
                    Submission)
from services import audit, compliance
from services import dashboard as dash
from services import reports as rpt
from services.notifications import notify_officials
from services.rules import all_fields
from services.submissions import process_submission, save_upload
from services.validation import (UploadError, dataframe_from_records, read_dataframe, validate_dataframe)
from utils import now, role_required

bp = Blueprint("stakeholder", __name__, url_prefix="/stakeholder")
stakeholder_only = role_required(ROLE_STAKEHOLDER)


def _me():
    return current_user.stakeholder


def _applicable_requirements():
    """Only active requirements that apply to this stakeholder's category (SRS 4.B)."""
    return [r for r in Requirement.query.filter_by(status="Active").order_by(Requirement.code)
            if r.applies_to(_me().category)]


@bp.route("/dashboard")
@stakeholder_only
def dashboard():
    me = _me()
    recs = ComplianceRecord.query.filter_by(stakeholder_id=me.id).all()
    counts = {s: sum(1 for r in recs if r.status == s) for s in STATUSES}
    returned = Submission.query.filter_by(stakeholder_id=me.id, status="Returned").all()
    cur = now()
    due = []
    for r in recs:
        d = compliance.effective_due_date(r.requirement, me.id)
        if r.status == PENDING and d:
            due.append((r, d, (d - cur).days))
    due.sort(key=lambda x: x[1])
    return render_template("stakeholder/dashboard.html", counts=counts, total=len(recs), recs=recs,
                           returned=returned, due=due)


# ------------------------------------------------------------------ submit
@bp.route("/requirement/<int:req_id>/schema")
@stakeholder_only
def requirement_schema(req_id):
    """Field list + hints so the portal form can be built dynamically from the rules."""
    req = db.get_or_404(Requirement, req_id)
    rules = req.rules
    fields = [{"name": c, "required": c in rules.get("mandatory_fields", []),
               "type": rules.get("types", {}).get(c, "text"),
               "range": rules.get("ranges", {}).get(c), "allowed": rules.get("allowed", {}).get(c)}
              for c in all_fields(rules)]
    due = compliance.effective_due_date(req, _me().id)
    return jsonify({"fields": fields, "period": req.period_label, "due": due and due.strftime("%d %b %Y")})


def _dataframe_from_request():
    """Build the DataFrame for the chosen mode. Returns (df, mode, file_bytes, filename, records)."""
    if request.form.get("mode") == "file":
        f = request.files.get("file")
        if not f or not f.filename:
            raise UploadError("Choose a file to upload.")
        data = f.read()
        df = read_dataframe(data, f.filename, tuple(current_app.config["ALLOWED_EXTENSIONS"]),
                            current_app.config["MAX_ROWS_PER_FILE"])
        return df, "File upload", data, f.filename, None
    record = {k[7:]: v for k, v in request.form.items() if k.startswith("field__")}
    return dataframe_from_records([record]), "Portal", None, None, [record]


@bp.route("/validate", methods=["POST"])
@stakeholder_only
def validate():
    """'Validate' button: returns the validation summary as JSON; nothing is saved."""
    req = db.session.get(Requirement, request.form.get("requirement_id", type=int) or 0)
    if not req or req.status != "Active" or not req.applies_to(_me().category):
        return jsonify({"error": "Choose a requirement that applies to you."}), 400
    try:
        df = _dataframe_from_request()[0]
    except UploadError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(validate_dataframe(df, req.rules, current_app.config["MAX_ISSUES_SHOWN"]).to_dict())


@bp.route("/submit", methods=["GET", "POST"])
@stakeholder_only
def submit():
    reqs = _applicable_requirements()
    if request.method == "POST":
        req = db.session.get(Requirement, request.form.get("requirement_id", type=int) or 0)
        period = request.form.get("period", "").strip()[:30]
        if not req or req not in reqs or not period:
            flash("Choose a requirement and enter the reporting period.", "error")
            return redirect(url_for("stakeholder.submit"))
        try:
            df, mode, data, fname, records = _dataframe_from_request()
        except UploadError as exc:
            flash(str(exc), "error")
            return redirect(url_for("stakeholder.submit", requirement_id=req.id, period=period))
        stored = save_upload(data, fname) if data else None
        sub, summary, rec = process_submission(_me(), req, period, mode, df, stored, fname, records)
        flash(f"Submission received. Status: {rec.status}. {rec.reason}.", "success" if rec.status != "Non-Compliant" else "error")
        return redirect(url_for("stakeholder.history"))
    return render_template("stakeholder/submit.html", reqs=reqs, selected=request.args.get("requirement_id", type=int),
                           period=request.args.get("period", ""))


# ----------------------------------------------------- history / reports
@bp.route("/history")
@stakeholder_only
def history():
    subs = Submission.query.filter_by(stakeholder_id=_me().id).order_by(Submission.submitted_at.desc()).all()
    return render_template("stakeholder/history.html", subs=subs)


@bp.route("/extensions", methods=["GET", "POST"])
@stakeholder_only
def extensions():
    me, cur = _me(), now()
    window = timedelta(days=current_app.config["EXTENSION_WINDOW_DAYS"])
    if request.method == "POST":
        req = db.session.get(Requirement, request.form.get("requirement_id", type=int) or 0)
        reason = request.form.get("reason", "").strip()[:255]
        rec = req and ComplianceRecord.query.filter_by(stakeholder_id=me.id, requirement_id=req.id,
                                                      period=req.period_label).first()
        due = req and compliance.effective_due_date(req, me.id)
        if not (req and rec and reason):
            flash("Choose a requirement and give a reason.", "error")
        elif rec.status != PENDING or req.status != "Active" or due - cur > window:
            flash(f"Extensions can be requested only for pending requirements within "
                  f"{current_app.config['EXTENSION_WINDOW_DAYS']} days of the due date.", "error")
        elif ExtensionRequest.query.filter_by(stakeholder_id=me.id, requirement_id=req.id, status="Requested").first():
            flash("You already have an open request for this requirement.", "error")
        else:
            db.session.add(ExtensionRequest(stakeholder_id=me.id, requirement_id=req.id, reason=reason))
            notify_officials("Extension", f"{me.name} requested an extension for {req.code}.")
            audit.log("EXTENSION_REQUESTED", f"{me.reg_no} {req.code}")
            db.session.commit()
            flash("Extension requested. The official has been notified.", "success")
        return redirect(url_for("stakeholder.extensions"))

    recs = ComplianceRecord.query.filter_by(stakeholder_id=me.id, status=PENDING).all()
    rows = []
    for r in recs:
        d = compliance.effective_due_date(r.requirement, me.id)
        rows.append((r.requirement, d, bool(d and d - cur <= window and r.requirement.status == "Active")))
    mine = ExtensionRequest.query.filter_by(stakeholder_id=me.id).order_by(ExtensionRequest.id.desc()).all()
    return render_template("stakeholder/extensions.html", rows=rows, mine=mine,
                           days=current_app.config["EXTENSION_WINDOW_DAYS"])
