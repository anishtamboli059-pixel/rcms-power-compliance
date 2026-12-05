"""Small shared helpers: time, role-based access control, CSRF protection."""
import secrets
from datetime import datetime
from functools import wraps

from flask import abort, current_app, request, session
from flask_login import current_user


def now() -> datetime:
    """Single place to get 'current time' (naive local time) so it is easy to mock."""
    return datetime.now()


# ---------------------------------------------------------------- RBAC
def role_required(*roles):
    """Allow only users whose role name is in `roles` (Module 1: Role-Based Access)."""
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                return current_app.login_manager.unauthorized()
            if current_user.role.name not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapper
    return decorator


# ---------------------------------------------------------------- CSRF
def init_csrf(app):
    """Minimal session-based CSRF protection for all state-changing form posts.
    The REST API (/api/...) is exempt because it authenticates with an API key."""

    def _token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_hex(16)
        return session["csrf_token"]

    app.jinja_env.globals["csrf_token"] = _token

    @app.before_request
    def _verify_csrf():
        if not app.config.get("CSRF_ENABLED", True):
            return
        if request.method in {"POST", "PUT", "PATCH", "DELETE"} and not request.path.startswith("/api/"):
            sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
            if not sent or not secrets.compare_digest(sent, session.get("csrf_token", "")):
                abort(400, "Invalid or missing CSRF token. Reload the page and try again.")
