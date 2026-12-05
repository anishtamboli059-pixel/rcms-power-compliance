"""Application factory + CLI commands.

Run (development):   flask --app app run --debug
First-time setup:    flask --app app init-db      (creates tables + roles)
Demo data:           flask --app app seed         (users, requirements, sample submissions)
Daily job:           flask --app app run-jobs     (recompute compliance, reminders, alerts)
"""
import os

import click
from flask import Flask, render_template

from config import Config
from extensions import db, login_manager
from utils import init_csrf


def create_app(config_class=Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_class)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    os.makedirs(os.path.join(app.root_path, "instance"), exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)
    init_csrf(app)

    from models import Notification, User

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    from blueprints import admin, api, auth, official, stakeholder
    for module in (auth, admin, official, stakeholder, api):
        app.register_blueprint(module.bp)

    @app.context_processor
    def inject_globals():
        from flask_login import current_user
        unread = 0
        if current_user.is_authenticated:
            unread = Notification.query.filter_by(user_id=current_user.id, is_read=False).count()
        return {"unread_count": unread}

    register_notification_routes(app)
    register_errors(app)
    register_cli(app)
    return app


def register_notification_routes(app):
    """Notification dashboard shared by officials and stakeholders."""
    from flask import redirect, request, url_for
    from flask_login import current_user, login_required
    from models import Notification

    @app.route("/notifications", methods=["GET", "POST"])
    @login_required
    def notifications():
        if request.method == "POST":
            Notification.query.filter_by(user_id=current_user.id, is_read=False).update({"is_read": True})
            db.session.commit()
            return redirect(url_for("notifications"))
        items = (Notification.query.filter_by(user_id=current_user.id)
                 .order_by(Notification.sent_on.desc()).limit(100).all())
        return render_template("notifications.html", items=items)


def register_errors(app):
    for code, title, text in [
        (400, "Request rejected", "The request could not be processed. Reload the page and try again."),
        (403, "Access denied", "Your role does not have permission to open this page."),
        (404, "Page not found", "That page does not exist."),
        (413, "File too large", "The upload is larger than the 5 MB limit."),
        (500, "Something went wrong", "The error has been logged. Your saved data is safe."),
    ]:
        app.register_error_handler(code, lambda e, c=code, t=title, x=text: (render_template("errors/error.html", code=c, title=t, text=x), c))


def register_cli(app):
    from models import (COMPLIANT, Role, ROLE_ADMIN, ROLE_OFFICIAL, ROLE_STAKEHOLDER)

    @app.cli.command("init-db")
    def init_db():
        """Create tables and the three roles."""
        db.create_all()
        perms = {ROLE_ADMIN: "manage_users", ROLE_OFFICIAL: "manage_requirements,review,reports",
                 ROLE_STAKEHOLDER: "submit,view_own"}
        for name, p in perms.items():
            if not Role.query.filter_by(name=name).first():
                db.session.add(Role(name=name, permissions=p))
        db.session.commit()
        click.echo("Database ready.")

    @app.cli.command("seed")
    def seed_cmd():
        """Load demo users, requirements and sample submissions."""
        from seed import seed_demo
        db.create_all()
        click.echo(seed_demo())

    @app.cli.command("run-jobs")
    def run_jobs():
        """Daily scheduled job (SRS 'Automatic Notifications')."""
        from services.notifications import run_daily_jobs
        click.echo(run_daily_jobs())


app = create_app()

if __name__ == "__main__":
    app.run(debug=True)
