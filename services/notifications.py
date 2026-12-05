"""In-app notifications + the scheduled jobs described in SRS 'Automatic Notifications'.

Email/SMS: this prototype writes every message to the dashboard and *logs* the e-mail/SMS
channel. Plug a real sender (smtplib / SMS gateway) into `_deliver_external` later."""
import logging
from datetime import timedelta

from flask import current_app

from extensions import db
from models import (NON_COMPLIANT, ROLE_OFFICIAL, ComplianceRecord, Notification, Requirement,
                    Stakeholder, User, Role)
from services import compliance
from utils import now

log = logging.getLogger(__name__)


def notify(user_id: int, type_: str, message: str, channel: str = "Dashboard", dedupe_today=False):
    """Create a notification. With dedupe_today the same message is not sent twice in one day."""
    if dedupe_today:
        start = now().replace(hour=0, minute=0, second=0, microsecond=0)
        if Notification.query.filter(Notification.user_id == user_id, Notification.message == message,
                                     Notification.sent_on >= start).first():
            return None
    n = Notification(user_id=user_id, type=type_, message=message[:255], channel=channel)
    db.session.add(n)
    _deliver_external(user_id, message)
    return n


def notify_officials(type_: str, message: str):
    for u in User.query.join(Role).filter(Role.name == ROLE_OFFICIAL, User.status != "Inactive"):
        notify(u.id, type_, message)


def _deliver_external(user_id: int, message: str):
    """Placeholder for e-mail / SMS delivery (kept as a log line in the prototype)."""
    log.info("[email/sms stub] to user %s: %s", user_id, message)


def run_daily_jobs(current_time=None) -> dict:
    """Daily job: recompute compliance, send deadline reminders and overdue alerts.
    Run with:  flask run-jobs     (schedule with cron / Task Scheduler at 12 AM)"""
    current_time = current_time or now()
    counts = compliance.run_sweep(current_time)
    window = current_time + timedelta(days=current_app.config["DUE_SOON_DAYS"])
    reminders = alerts = 0

    # 7-day deadline reminders for stakeholders who have not yet complied
    pending = ComplianceRecord.query.filter(ComplianceRecord.status == "Pending").all()
    for rec in pending:
        due = compliance.effective_due_date(rec.requirement, rec.stakeholder_id)
        if due and current_time <= due <= window and rec.stakeholder.user_id:
            days = max((due - current_time).days, 0)
            notify(rec.stakeholder.user_id, "Reminder",
                   f"{rec.requirement.code} is due in {days} day(s) ({due:%d %b %Y}).", dedupe_today=True)
            reminders += 1

    # Non-compliance alerts for officials and stakeholders
    for rec in ComplianceRecord.query.filter_by(status=NON_COMPLIANT).all():
        msg = f"{rec.stakeholder.name}: {rec.requirement.code} is Non-Compliant - {rec.reason}"
        notify_officials("Alert", msg) if current_time.weekday() == 0 else None  # weekly, Mondays
        if rec.stakeholder.user_id:
            notify(rec.stakeholder.user_id, "Alert", f"{rec.requirement.code} is Non-Compliant.",
                   dedupe_today=True)
        alerts += 1
    db.session.commit()
    return {"status_counts": counts, "reminders": reminders, "alerts": alerts}
