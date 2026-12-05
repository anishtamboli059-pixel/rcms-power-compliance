"""Database models. They follow the table structures in SRS section 9
(Users, Roles, Stakeholders, Officials, Admins, Requirements, Submissions,
ValidationResults, ComplianceRecords, ExtensionRequests, Notifications, AuditLogs).
A few small extras are marked "(extra)"."""
import json
import secrets

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from extensions import db
from utils import now

# ---- Constants used across the app --------------------------------------
ROLE_ADMIN, ROLE_OFFICIAL, ROLE_STAKEHOLDER = "Admin", "Official", "Stakeholder"
COMPLIANT, PENDING, NON_COMPLIANT = "Compliant", "Pending", "Non-Compliant"
STATUSES = (COMPLIANT, PENDING, NON_COMPLIANT)
CATEGORIES = ("Generation", "Transmission", "Distribution", "Other")
FREQUENCIES = ("Monthly", "Quarterly", "Half-yearly", "Annual", "One-time")


class Role(db.Model):
    __tablename__ = "roles"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(30), unique=True, nullable=False)
    permissions = db.Column(db.String(255))


class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)                 # (extra) display name
    username = db.Column(db.String(100), unique=True, nullable=False)  # email id = login id
    password_hash = db.Column(db.String(255), nullable=False)
    role_id = db.Column(db.Integer, db.ForeignKey("roles.id"), nullable=False)
    status = db.Column(db.String(15), default="Active")              # Active / Inactive / Locked
    failed_attempts = db.Column(db.Integer, default=0)
    locked_until = db.Column(db.DateTime)                            # (extra) 24h lockout end

    role = db.relationship("Role")

    # -- password handling: only a salted hash is ever stored
    def set_password(self, raw: str):
        self.password_hash = generate_password_hash(raw)

    def check_password(self, raw: str) -> bool:
        return check_password_hash(self.password_hash, raw)

    # -- Flask-Login: inactive accounts cannot log in
    @property
    def is_active(self):
        return self.status != "Inactive"

    def is_locked(self) -> bool:
        return bool(self.locked_until and self.locked_until > now())


class Stakeholder(db.Model):
    __tablename__ = "stakeholders"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    name = db.Column(db.String(150), nullable=False)
    reg_no = db.Column(db.String(30), unique=True, nullable=False)
    category = db.Column(db.String(20))
    region = db.Column(db.String(50))
    contact_person = db.Column(db.String(100))
    email = db.Column(db.String(100))
    mobile = db.Column(db.String(15))
    address = db.Column(db.String(255))
    status = db.Column(db.String(15), default="Active")
    api_key = db.Column(db.String(64), unique=True,                  # (extra) REST channel
                        default=lambda: secrets.token_urlsafe(24))

    user = db.relationship("User", backref=db.backref("stakeholder", uselist=False))


class Official(db.Model):
    __tablename__ = "officials"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    name = db.Column(db.String(100), nullable=False)
    designation = db.Column(db.String(100))
    user = db.relationship("User", backref=db.backref("official", uselist=False))


class Admin(db.Model):
    __tablename__ = "admins"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    name = db.Column(db.String(100), nullable=False)
    user = db.relationship("User", backref=db.backref("admin", uselist=False))


class Requirement(db.Model):
    __tablename__ = "requirements"
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(30), unique=True, nullable=False)
    title = db.Column(db.String(200), nullable=False)
    applicable_category = db.Column(db.String(100), default="All")  # "All" or comma list
    frequency = db.Column(db.String(20))
    due_date = db.Column(db.DateTime)                                # current cycle deadline
    period_label = db.Column(db.String(30))                          # (extra) e.g. "2026-Q3"
    data_format = db.Column(db.String(20), default="Excel/CSV/JSON")  # (extra)
    description = db.Column(db.String(500))                          # (extra)
    rule_config = db.Column(db.Text, default="{}")                   # JSON, see services/rules.py
    status = db.Column(db.String(15), default="Active")              # Active / Archived

    @property
    def rules(self) -> dict:
        try:
            return json.loads(self.rule_config or "{}")
        except json.JSONDecodeError:
            return {}

    @rules.setter
    def rules(self, value: dict):
        self.rule_config = json.dumps(value)

    def applies_to(self, category: str) -> bool:
        cats = [c.strip() for c in (self.applicable_category or "All").split(",") if c.strip()]
        return not cats or "All" in cats or category in cats


class Submission(db.Model):
    __tablename__ = "submissions"
    id = db.Column(db.Integer, primary_key=True)
    stakeholder_id = db.Column(db.Integer, db.ForeignKey("stakeholders.id"), nullable=False)
    requirement_id = db.Column(db.Integer, db.ForeignKey("requirements.id"), nullable=False)
    period = db.Column(db.String(30))                                 # (extra) reporting period
    mode = db.Column(db.String(15), nullable=False)                   # API / Portal / File upload
    submitted_at = db.Column(db.DateTime, nullable=False, default=now)
    file_path = db.Column(db.String(255))
    original_filename = db.Column(db.String(255))                     # (extra)
    payload = db.Column(db.Text)                                      # (extra) JSON for portal/API rows
    status = db.Column(db.String(20), default="Submitted")  # Submitted/Returned/Accepted/Resubmitted
    remarks = db.Column(db.String(255))

    stakeholder = db.relationship("Stakeholder", backref="submissions")
    requirement = db.relationship("Requirement", backref="submissions")
    validation = db.relationship("ValidationResult", uselist=False, backref="submission",
                                 cascade="all, delete-orphan")


class ValidationResult(db.Model):
    __tablename__ = "validation_results"
    id = db.Column(db.Integer, primary_key=True)
    submission_id = db.Column(db.Integer, db.ForeignKey("submissions.id"), nullable=False)
    records_read = db.Column(db.Integer, default=0)
    missing_fields = db.Column(db.Integer, default=0)
    format_errors = db.Column(db.Integer, default=0)
    validated_on = db.Column(db.DateTime, default=now)
    details = db.Column(db.Text)                                      # (extra) JSON list of issues

    @property
    def is_valid(self) -> bool:
        return (self.records_read or 0) > 0 and not self.missing_fields and not self.format_errors

    @property
    def issues(self) -> list:
        try:
            return json.loads(self.details or "[]")
        except json.JSONDecodeError:
            return []


class ComplianceRecord(db.Model):
    """One row per stakeholder x requirement x period. Updated on every evaluation."""
    __tablename__ = "compliance_records"
    __table_args__ = (db.UniqueConstraint("stakeholder_id", "requirement_id", "period"),)
    id = db.Column(db.Integer, primary_key=True)
    stakeholder_id = db.Column(db.Integer, db.ForeignKey("stakeholders.id"), nullable=False)
    requirement_id = db.Column(db.Integer, db.ForeignKey("requirements.id"), nullable=False)
    period = db.Column(db.String(30))
    submission_id = db.Column(db.Integer, db.ForeignKey("submissions.id"))
    status = db.Column(db.String(15), nullable=False)                 # Compliant/Pending/Non-Compliant
    reason = db.Column(db.String(255))                                # (extra) why the engine chose it
    manual_override = db.Column(db.Boolean, default=False)            # (extra) official decision wins
    evaluated_on = db.Column(db.DateTime, default=now)

    stakeholder = db.relationship("Stakeholder")
    requirement = db.relationship("Requirement")
    submission = db.relationship("Submission")


class ExtensionRequest(db.Model):
    __tablename__ = "extension_requests"
    id = db.Column(db.Integer, primary_key=True)
    stakeholder_id = db.Column(db.Integer, db.ForeignKey("stakeholders.id"), nullable=False)
    requirement_id = db.Column(db.Integer, db.ForeignKey("requirements.id"), nullable=False)
    reason = db.Column(db.String(255), nullable=False)
    requested_on = db.Column(db.DateTime, default=now)
    new_due_date = db.Column(db.DateTime)
    status = db.Column(db.String(15), default="Requested")           # Requested/Approved/Rejected

    stakeholder = db.relationship("Stakeholder")
    requirement = db.relationship("Requirement")


class Notification(db.Model):
    __tablename__ = "notifications"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    type = db.Column(db.String(20))                                   # Reminder/Alert/Status change/Extension
    message = db.Column(db.String(255), nullable=False)
    channel = db.Column(db.String(15), default="Dashboard")           # Dashboard / Email / SMS
    sent_on = db.Column(db.DateTime, default=now)
    is_read = db.Column(db.Boolean, default=False)                    # (extra)


class AuditLog(db.Model):
    __tablename__ = "audit_logs"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    action = db.Column(db.String(60), nullable=False)
    detail = db.Column(db.String(255))
    ip_address = db.Column(db.String(45))                             # (extra)
    timestamp = db.Column(db.DateTime, default=now)

    user = db.relationship("User")
