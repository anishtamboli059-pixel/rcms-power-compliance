# Regulatory Compliance Management and Monitoring System — Power Sector

Minor Project, RGPV University · Ministry of Power (LN 384)
Flask · SQLAlchemy (SQLite / PostgreSQL) · pandas · openpyxl · ReportLab · Chart.js

Stakeholders submit compliance data (portal form, Excel/CSV/JSON upload, or REST API). The system
validates it with pandas, a rule engine marks each requirement **Compliant / Pending / Non-Compliant**,
and officials monitor everything on a dashboard with PDF/Excel export.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
flask --app app init-db        # create tables + roles
flask --app app seed           # demo users, requirements, sample submissions
flask --app app run --debug    # http://127.0.0.1:5000
```

| Role | Login | Password |
|---|---|---|
| Admin | admin@mop.gov.in | Admin@123 |
| Regulatory Official | official@mop.gov.in | Official@123 |
| Stakeholder (Generation) | sunrise@example.in | Stake@123 |
| Stakeholder (Transmission) | gridlink@example.in | Stake@123 |
| Stakeholder (Distribution) | cityelectric@example.in | Stake@123 |

Try `sample_data/generation_valid.csv` (passes) and `generation_errors.csv` (missing fields + format
errors) on the stakeholder **Submit data** page. Run tests with `pytest`.
Set `SECRET_KEY` (and optionally `DATABASE_URL` for PostgreSQL) via environment variables — see `.env.example`.

## Project structure

```
app.py               app factory, notification page, error pages, CLI (init-db, seed, run-jobs)
config.py            all settings (limits, lockout, due-soon window, upload types)
models.py            tables from SRS section 9
seed.py              demo data
utils.py             role_required decorator, CSRF protection, now()
blueprints/          auth.py  admin.py  official.py  stakeholder.py  api.py   (routes only)
services/            business logic, no Flask routing:
  validation.py        MODULE 2  read file -> DataFrame -> standardise -> validate(rules)
  rules.py             rule JSON <-> the officials' simple text form
  compliance.py        MODULE 3  classify() rule engine + daily sweep
  submissions.py       shared pipeline: validate -> store -> evaluate -> notify -> audit
  dashboard.py         MODULE 4  status counts + chart data
  reports.py           MODULE 4  report data + PDF / Excel export
  notifications.py     in-app notifications + daily job (reminders, alerts)
  audit.py             audit trail
templates/ static/   Jinja templates, CSS, submit.js, vendored Chart.js (works offline)
tests/               validation, rule engine, and app-level tests
sample_data/         CSV/JSON files for demos
```

## How the rule engine decides (SRS 4.B)

| Status | Condition |
|---|---|
| Compliant | all mandatory fields valid **and** submitted on/before the due date |
| Pending | not yet due, awaiting submission, validation errors but still before the due date, or returned for correction |
| Non-Compliant | due date passed with no valid submission, valid but late, or errors not corrected by the due date |

`services/compliance.py::classify()` is a pure function, so the logic is easy to unit test and explain.
`flask --app app run-jobs` re-evaluates everything (overdue items flip automatically) and creates
7-day reminders and non-compliance alerts. Schedule it daily with cron / Task Scheduler.
An official's accept / return / mark-non-compliant decision overrides the engine until a new submission arrives.
A later invalid upload never downgrades an earlier valid on-time one.

## Rule configuration

Officials write rules in plain text on **Requirements & rules** (stored as JSON in `requirements.rule_config`):

```
Mandatory:  plant_id, month, generation_mwh
Types:      generation_mwh: number        (text, number, integer, date, month, email)
Ranges:     plant_load_factor: 0 - 100
Allowed:    fuel_type: Coal | Gas | Hydro | Solar | Wind
```
The stakeholder portal form is generated from these rules, and uploaded column headers are matched
ignoring case/spaces (`Plant ID` = `plant_id`).

## REST API (submission mode "API")

```bash
curl -X POST http://127.0.0.1:5000/api/v1/submissions \
  -H "X-API-Key: <stakeholder api_key from the stakeholders table>" -H "Content-Type: application/json" \
  -d '{"requirement_code":"CEA-GEN-M","period":"2026-11","records":[{"plant_id":"P1","month":"2026-11","fuel_type":"Wind","generation_mwh":12}]}'
```

## Security features implemented
Hashed passwords, 5-attempt / 24-hour lockout, role-based route protection, CSRF tokens on every form,
upload whitelist + size/row limits + random server-side filenames, generic login error messages,
spreadsheet-formula neutralising on Excel export, audit log of logins/submissions/reviews/rule changes.

## Known simplifications (good "future scope" for your report)
- E-mail / SMS delivery is a logging stub (`notifications._deliver_external`); dashboard notifications are real.
- Temporary passwords are shown once on screen instead of being e-mailed; no forgot-password flow yet.
- Stakeholders are registered by officials (admins create Admin/Official accounts) — a small deviation from the SRS.
- Database migrations (Flask-Migrate/Alembic), scheduled jobs via APScheduler/Celery, bulk user import, and
  scanned-file (antivirus) checks are not included.
- Use PostgreSQL + a production server (gunicorn) and a real `SECRET_KEY` for any deployment.

## Put it on GitHub
```bash
git init && git add . && git commit -m "Initial commit: RCMS minor project"
git branch -M main && git remote add origin https://github.com/<you>/rcms-power-sector.git && git push -u origin main
```
