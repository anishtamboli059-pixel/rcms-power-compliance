"""MODULE 1 - Login, logout, account lockout and role-based redirect."""
from datetime import timedelta

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from extensions import db
from models import ROLE_ADMIN, ROLE_OFFICIAL, User
from services import audit
from utils import now

bp = Blueprint("auth", __name__)


def home_for(user) -> str:
    """Dashboard URL for the user's role (SRS: redirect to role dashboard)."""
    if user.role.name == ROLE_ADMIN:
        return url_for("admin.users")
    if user.role.name == ROLE_OFFICIAL:
        return url_for("official.dashboard")
    return url_for("stakeholder.dashboard")


@bp.route("/")
def index():
    return redirect(home_for(current_user) if current_user.is_authenticated else url_for("auth.login"))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(home_for(current_user))
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        user = User.query.filter_by(username=username).first()
        cfg = current_app.config

        if user and user.is_locked():
            flash(f"Account locked until {user.locked_until:%d %b %Y %H:%M} after too many failed attempts.", "error")
        elif user and user.status == "Inactive":
            flash("This account is deactivated. Contact the administrator.", "error")
        elif user and user.check_password(password):
            # a lock that has expired is cleared on the next good login
            user.failed_attempts, user.locked_until = 0, None
            if user.status == "Locked":
                user.status = "Active"
            audit.log("LOGIN", username, user_id=user.id)
            db.session.commit()
            login_user(user)
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else home_for(user))
        else:
            if user:
                user.failed_attempts = (user.failed_attempts or 0) + 1
                if user.failed_attempts >= cfg["MAX_LOGIN_ATTEMPTS"]:
                    user.status, user.locked_until = "Locked", now() + timedelta(hours=cfg["LOCKOUT_HOURS"])
                    audit.log("ACCOUNT_LOCKED", username, user_id=user.id)
                db.session.commit()
            # same message either way, so attackers cannot discover which e-mails exist
            flash("Incorrect e-mail or password.", "error")
    return render_template("auth/login.html")


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    audit.log("LOGOUT", current_user.username)
    db.session.commit()
    logout_user()
    return redirect(url_for("auth.login"))
