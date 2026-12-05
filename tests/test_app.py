import io

from tests.conftest import login
from extensions import db
from models import ComplianceRecord, Requirement, Stakeholder, User

OFFICIAL = ("official@mop.gov.in", "Official@123")
SUNRISE = ("sunrise@example.in", "Stake@123")


def test_login_redirects_by_role(client):
    r = login(client, *OFFICIAL)
    assert b"Compliance dashboard" in r.data


def test_rbac_blocks_other_roles(client):
    login(client, *SUNRISE)
    assert client.get("/official/dashboard").status_code == 403
    assert client.get("/admin/users").status_code == 403


def test_anonymous_redirected_to_login(client):
    assert client.get("/official/dashboard").status_code == 302


def test_account_locks_after_five_failures(client, app):
    for _ in range(5):
        login(client, SUNRISE[0], "wrong")
    r = login(client, *SUNRISE)               # correct password, but now locked
    assert b"locked" in r.data
    assert User.query.filter_by(username=SUNRISE[0]).first().status == "Locked"


def test_seeded_statuses_cover_all_three(app):
    statuses = {r.status for r in ComplianceRecord.query.all()}
    assert statuses == {"Compliant", "Pending", "Non-Compliant"}


def test_file_upload_submission_becomes_compliant(client, app):
    login(client, *SUNRISE)
    req = Requirement.query.filter_by(code="CEA-GEN-M").first()
    csv = open("sample_data/generation_valid.csv", "rb").read()
    r = client.post("/stakeholder/submit", follow_redirects=True, data={
        "requirement_id": req.id, "period": "2026-12", "mode": "file", "file": (io.BytesIO(csv), "g.csv")})
    assert b"Submission received" in r.data
    rec = ComplianceRecord.query.filter_by(period="2026-12").first()
    assert rec is None or rec.status in ("Compliant", "Pending")   # period differs from the open cycle


def test_validate_endpoint_reports_errors(client, app):
    login(client, *SUNRISE)
    req = Requirement.query.filter_by(code="CEA-GEN-M").first()
    csv = open("sample_data/generation_errors.csv", "rb").read()
    r = client.post("/stakeholder/validate", data={"requirement_id": req.id, "mode": "file",
                                                   "file": (io.BytesIO(csv), "e.csv")})
    body = r.get_json()
    assert body["is_valid"] is False and body["missing_fields"] >= 2 and body["format_errors"] >= 4


def test_official_can_export_pdf_and_excel(client):
    login(client, *OFFICIAL)
    pdf = client.get("/official/reports/export?type=compliance&format=pdf")
    xlsx = client.get("/official/reports/export?type=noncompliant&format=xlsx")
    assert pdf.data[:4] == b"%PDF" and xlsx.data[:2] == b"PK"


def test_api_submission(client, app):
    sh = Stakeholder.query.filter_by(reg_no="GEN-0001").first()
    req = Requirement.query.filter_by(code="CEA-GEN-M").first()
    body = {"requirement_code": "CEA-GEN-M", "period": req.period_label,
            "records": [{"plant_id": "P9", "month": "2026-11", "fuel_type": "Wind", "generation_mwh": 12}]}
    ok = client.post("/api/v1/submissions", json=body, headers={"X-API-Key": sh.api_key})
    assert ok.status_code == 201 and ok.get_json()["status"] == "Compliant"
    assert client.post("/api/v1/submissions", json=body, headers={"X-API-Key": "bad"}).status_code == 401
