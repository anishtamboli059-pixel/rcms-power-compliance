"""Demo data so the dashboard is populated on first run (also handy for the viva demo).

Logins created (change these in real use!):
  admin@mop.gov.in        / Admin@123      (Admin)
  official@mop.gov.in     / Official@123   (Regulatory Official)
  sunrise@example.in      / Stake@123      (Generation stakeholder)
  gridlink@example.in     / Stake@123      (Transmission stakeholder)
  cityelectric@example.in / Stake@123      (Distribution stakeholder)
"""
from datetime import timedelta
from pathlib import Path

import pandas as pd

from extensions import db
from models import (ROLE_ADMIN, ROLE_OFFICIAL, ROLE_STAKEHOLDER, Admin, Official, Requirement, Role,
                    Stakeholder, User)
from services import compliance
from services.submissions import process_submission
from utils import now

SAMPLES = Path(__file__).parent / "sample_data"

GEN_RULES = {"mandatory_fields": ["plant_id", "month", "fuel_type", "generation_mwh"],
             "types": {"month": "month", "generation_mwh": "number", "contact_email": "email"},
             "ranges": {"plant_load_factor": {"min": 0, "max": 100}},
             "allowed": {"fuel_type": ["Coal", "Gas", "Hydro", "Solar", "Wind"]}}
TRN_RULES = {"mandatory_fields": ["line_id", "quarter_end", "availability_pct"],
             "types": {"quarter_end": "date", "availability_pct": "number"},
             "ranges": {"availability_pct": {"min": 90, "max": 100}}, "allowed": {}}
DIS_RULES = {"mandatory_fields": ["feeder_id", "month", "atc_loss_pct"],
             "types": {"month": "month", "atc_loss_pct": "number", "feeder_id": "text"},
             "ranges": {"atc_loss_pct": {"min": 0, "max": 40}}, "allowed": {}}
ANN_RULES = {"mandatory_fields": ["entity_name", "financial_year", "declaration"],
             "types": {"financial_year": "text"}, "ranges": {}, "allowed": {"declaration": ["Yes", "No"]}}


def _user(name, email, role, password):
    u = User(name=name, username=email, role=Role.query.filter_by(name=role).first())
    u.set_password(password)
    db.session.add(u)
    db.session.flush()
    return u


def seed_demo() -> str:
    from flask import current_app
    if User.query.first():
        return "Database already has users - seed skipped."
    for name in (ROLE_ADMIN, ROLE_OFFICIAL, ROLE_STAKEHOLDER):
        if not Role.query.filter_by(name=name).first():
            db.session.add(Role(name=name))
    db.session.flush()

    a = _user("System Admin", "admin@mop.gov.in", ROLE_ADMIN, "Admin@123")
    db.session.add(Admin(user_id=a.id, name=a.name))
    o = _user("R. Verma", "official@mop.gov.in", ROLE_OFFICIAL, "Official@123")
    db.session.add(Official(user_id=o.id, name=o.name, designation="Under Secretary, MoP"))

    shs = {}
    for key, name, reg, cat, region, email in [
        ("gen", "Sunrise Power Ltd", "GEN-0001", "Generation", "Madhya Pradesh", "sunrise@example.in"),
        ("trn", "GridLink Transmission Co", "TRN-0001", "Transmission", "Rajasthan", "gridlink@example.in"),
        ("dis", "City Electric Distribution", "DIS-0001", "Distribution", "Maharashtra", "cityelectric@example.in")]:
        u = _user(name + " (nodal officer)", email, ROLE_STAKEHOLDER, "Stake@123")
        shs[key] = Stakeholder(user_id=u.id, name=name, reg_no=reg, category=cat, region=region,
                               contact_person=u.name, email=email)
        db.session.add(shs[key])

    n = now()
    reqs = {}
    for key, code, title, cats, freq, days, label, rules in [
        ("gen", "CEA-GEN-M", "Monthly generation & plant load factor", "Generation", "Monthly", 5, n.strftime("%Y-%m"), GEN_RULES),
        ("trn", "CEA-TRN-Q", "Quarterly transmission line availability", "Transmission", "Quarterly", -10, "2026-Q3", TRN_RULES),
        ("dis", "CEA-DIS-M", "Monthly AT&C loss report", "Distribution", "Monthly", 2, n.strftime("%Y-%m"), DIS_RULES),
        ("ann", "MOP-ALL-A", "Annual compliance declaration", "All", "Annual", 40, "FY2026-27", ANN_RULES)]:
        reqs[key] = Requirement(code=code, title=title, applicable_category=cats, frequency=freq,
                                due_date=(n + timedelta(days=days)).replace(hour=23, minute=59),
                                period_label=label, rules=rules, description=title)
        db.session.add(reqs[key])
    db.session.commit()

    # --- sample submissions through the real pipeline ---
    gen_df = pd.read_csv(SAMPLES / "generation_valid.csv", dtype=str)
    process_submission(shs["gen"], reqs["gen"], reqs["gen"].period_label, "File upload", gen_df,
                       original_filename="generation_valid.csv", submitted_at=n - timedelta(days=1))
    bad_trn = pd.DataFrame([{"line_id": "L-400KV-12", "quarter_end": "30/09/2026", "availability_pct": "88.2"}])
    process_submission(shs["trn"], reqs["trn"], "2026-Q3", "Portal", bad_trn, records=bad_trn.to_dict("records"),
                       submitted_at=n - timedelta(days=12))
    bad_dis = pd.DataFrame([{"feeder_id": "F-11", "month": n.strftime("%Y-%m"), "atc_loss_pct": ""}])
    process_submission(shs["dis"], reqs["dis"], reqs["dis"].period_label, "Portal", bad_dis,
                       records=bad_dis.to_dict("records"), submitted_at=n - timedelta(hours=3))
    counts = compliance.run_sweep()
    return f"Demo data loaded. Status counts: {counts}. See seed.py for demo logins."
