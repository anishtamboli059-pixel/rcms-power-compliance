"""REST channel (SRS: 'API' submission mode). Stakeholders POST JSON with their API key:

  POST /api/v1/submissions
  Header:  X-API-Key: <stakeholder api key>
  Body:    {"requirement_code": "CEA-GEN-M", "period": "2026-10", "records": [ {...}, {...} ]}
"""
from flask import Blueprint, jsonify, request

from models import Requirement, Stakeholder
from services.submissions import process_submission
from services.validation import UploadError, dataframe_from_records

bp = Blueprint("api", __name__, url_prefix="/api/v1")


@bp.route("/submissions", methods=["POST"])
def create_submission():
    sh = Stakeholder.query.filter_by(api_key=request.headers.get("X-API-Key", "")).first()
    if not sh or sh.status != "Active":
        return jsonify({"error": "Invalid or inactive API key."}), 401
    body = request.get_json(silent=True) or {}
    req = Requirement.query.filter_by(code=str(body.get("requirement_code", "")), status="Active").first()
    period = str(body.get("period", "")).strip()[:30]
    if not req or not req.applies_to(sh.category) or not period:
        return jsonify({"error": "Unknown requirement_code, not applicable to you, or missing period."}), 400
    records = body.get("records")
    if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
        return jsonify({"error": "'records' must be a list of objects."}), 400
    try:
        df = dataframe_from_records(records)
    except UploadError as exc:
        return jsonify({"error": str(exc)}), 400
    sub, summary, rec = process_submission(sh, req, period, "API", df, records=records)
    return jsonify({"submission_id": sub.id, "status": rec.status, "reason": rec.reason,
                    "validation": summary.to_dict()}), 201
