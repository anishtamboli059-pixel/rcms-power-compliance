"""Audit trail (SRS: login, submission, acceptance, rule updates must be traceable)."""
from flask import has_request_context, request
from flask_login import current_user

from extensions import db
from models import AuditLog


def log(action: str, detail: str = "", user_id=None):
    """Add an audit entry to the current session (caller commits)."""
    in_request = has_request_context()
    if user_id is None and in_request and current_user.is_authenticated:
        user_id = current_user.id
    ip = request.remote_addr if in_request else None
    db.session.add(AuditLog(user_id=user_id, action=action, detail=detail[:255], ip_address=ip))
