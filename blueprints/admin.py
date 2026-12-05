"""Administrator: create / manage user accounts (Official and Admin accounts here;
stakeholder accounts are created by officials when they register a stakeholder)."""
import secrets

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user

from extensions import db
from models import ROLE_ADMIN, ROLE_OFFICIAL, Admin, Official, Role, User
from services import audit
from utils import role_required

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.route("/users", methods=["GET", "POST"])
@role_required(ROLE_ADMIN)
def users():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        role_name = request.form.get("role")
        if not name or "@" not in email or role_name not in (ROLE_ADMIN, ROLE_OFFICIAL):
            flash("Enter a name, a valid e-mail and a role.", "error")
        elif User.query.filter_by(username=email).first():
            flash("A user with this e-mail already exists.", "error")
        else:
            temp = secrets.token_urlsafe(9)
            user = User(name=name, username=email, role=Role.query.filter_by(name=role_name).first())
            user.set_password(temp)
            db.session.add(user)
            db.session.flush()
            if role_name == ROLE_OFFICIAL:
                db.session.add(Official(user_id=user.id, name=name, designation=request.form.get("designation")))
            else:
                db.session.add(Admin(user_id=user.id, name=name))
            audit.log("USER_CREATED", f"{email} as {role_name}")
            db.session.commit()
            flash(f"User created. Temporary password (shown once): {temp}", "success")
        return redirect(url_for("admin.users"))

    q = request.args.get("q", "").strip()
    query = User.query
    if q:
        query = query.filter(db.or_(User.name.ilike(f"%{q}%"), User.username.ilike(f"%{q}%")))
    return render_template("admin/users.html", users=query.order_by(User.name).all(), q=q)


@bp.route("/users/<int:user_id>/toggle", methods=["POST"])
@role_required(ROLE_ADMIN)
def toggle(user_id):
    user = db.get_or_404(User, user_id)
    if user.id == current_user.id:
        flash("You cannot deactivate your own account.", "error")
        return redirect(url_for("admin.users"))
    if user.status == "Active":
        user.status = "Inactive"
    else:                                   # Inactive or Locked -> Active (also unlocks)
        user.status, user.failed_attempts, user.locked_until = "Active", 0, None
    audit.log("USER_STATUS", f"{user.username} -> {user.status}")
    db.session.commit()
    flash(f"{user.username} is now {user.status}.", "success")
    return redirect(url_for("admin.users"))
