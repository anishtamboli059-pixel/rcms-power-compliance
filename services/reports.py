"""MODULE 4 - report data + PDF (ReportLab) and Excel (openpyxl) export.

Each report is a function(filters) -> (title, headers, rows). The same rows feed the
on-screen preview, the PDF and the Excel file, so the figures always match."""
import io
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from models import COMPLIANT, NON_COMPLIANT, PENDING, ComplianceRecord, Submission
from services.dashboard import filtered_records
from utils import now

fmt_dt = lambda d: d.strftime("%d %b %Y") if d else "-"


def _compliance_rows(filters, status=None, stakeholder_id=None):
    q = filtered_records(filters, stakeholder_id)
    if status:
        q = q.filter(ComplianceRecord.status == status)
    return [[r.stakeholder.name, r.requirement.code, r.period or "-", fmt_dt(r.requirement.due_date),
             r.status, r.reason or ""]
            for r in q.order_by(ComplianceRecord.stakeholder_id, ComplianceRecord.requirement_id).all()]


COMPLIANCE_HEAD = ["Stakeholder", "Requirement", "Period", "Due date", "Status", "Reason"]


def compliance_report(filters, stakeholder_id=None):
    return "Compliance status report", COMPLIANCE_HEAD, _compliance_rows(filters, None, stakeholder_id)


def pending_report(filters, stakeholder_id=None):
    return "Pending submissions", COMPLIANCE_HEAD, _compliance_rows(filters, PENDING, stakeholder_id)


def non_compliance_report(filters, stakeholder_id=None):
    return "Non-compliance report", COMPLIANCE_HEAD, _compliance_rows(filters, NON_COMPLIANT, stakeholder_id)


def submission_report(filters, stakeholder_id=None):
    q = Submission.query
    sid = stakeholder_id or filters.get("stakeholder_id")
    if sid:
        q = q.filter_by(stakeholder_id=sid)
    if filters.get("requirement_id"):
        q = q.filter_by(requirement_id=filters["requirement_id"])
    if filters.get("date_from"):
        q = q.filter(Submission.submitted_at >= filters["date_from"])
    if filters.get("date_to"):
        q = q.filter(Submission.submitted_at < filters["date_to"].replace(hour=23, minute=59, second=59))
    rows = [[s.stakeholder.name, s.requirement.code, s.period or "-", s.mode,
             s.submitted_at.strftime("%d %b %Y %H:%M"), s.status,
             "Valid" if s.validation and s.validation.is_valid else "Has errors"]
            for s in q.order_by(Submission.submitted_at.desc()).all()]
    return ("Submission status report",
            ["Stakeholder", "Requirement", "Period", "Mode", "Submitted", "Status", "Validation"], rows)


def validation_report(filters, stakeholder_id=None):
    q = Submission.query
    sid = stakeholder_id or filters.get("stakeholder_id")
    if sid:
        q = q.filter_by(stakeholder_id=sid)
    if filters.get("requirement_id"):
        q = q.filter_by(requirement_id=filters["requirement_id"])
    rows = [[s.stakeholder.name, s.requirement.code, s.submitted_at.strftime("%d %b %Y"),
             s.validation.records_read, s.validation.missing_fields, s.validation.format_errors]
            for s in q.order_by(Submission.submitted_at.desc()).all() if s.validation]
    return ("Validation summary",
            ["Stakeholder", "Requirement", "Submitted", "Records read", "Missing fields", "Format errors"], rows)


REPORTS = {"compliance": compliance_report, "pending": pending_report,
           "noncompliant": non_compliance_report, "submissions": submission_report,
           "validation": validation_report}
REPORT_LABELS = {"compliance": "Compliance status", "pending": "Pending submissions",
                 "noncompliant": "Non-compliance", "submissions": "Submission status",
                 "validation": "Validation summary"}


# ------------------------------------------------------------------ exporters
def _safe(v):
    """Neutralise spreadsheet formula injection (cells starting with = + - @)."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@"):
        return "'" + v
    return v


def to_excel(title, headers, rows) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = title[:31]
    ws.append([title])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([f"Generated {now():%d %b %Y %H:%M}"])
    ws.append([])
    ws.append(headers)
    for c in ws[4]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3A4D")
        c.alignment = Alignment(vertical="center")
    fills = {COMPLIANT: "D6F0E0", PENDING: "FBEBC8", NON_COMPLIANT: "F9D7D3"}
    for row in rows:
        ws.append([_safe(v) for v in row])
        status = next((v for v in row if v in fills), None)
        if status:
            ws.cell(row=ws.max_row, column=row.index(status) + 1).fill = PatternFill("solid", fgColor=fills[status])
    for i, h in enumerate(headers, 1):
        width = max([len(str(h))] + [len(str(r[i - 1])) for r in rows[:200]] or [10])
        ws.column_dimensions[get_column_letter(i)].width = min(width + 3, 60)
    ws.freeze_panes = "A5"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_pdf(title, headers, rows, filter_note="") -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=28, rightMargin=28,
                            topMargin=30, bottomMargin=30, title=title)
    styles = getSampleStyleSheet()
    cell = styles["BodyText"].clone("cell", fontSize=8, leading=10)
    story = [Paragraph("Ministry of Power - Regulatory Compliance Monitoring", styles["Normal"]),
             Paragraph(title, styles["Title"]),
             Paragraph(f"Generated {now():%d %b %Y %H:%M}" + (f" | {filter_note}" if filter_note else ""),
                       styles["Normal"]),
             Spacer(1, 10)]
    data = [[Paragraph(f"<b>{h}</b>", cell) for h in headers]]
    data += [[Paragraph(str(v).replace("<", "&lt;"), cell) for v in r] for r in rows] or \
            [[Paragraph("No records for the selected filters.", cell)] + [""] * (len(headers) - 1)]
    table = Table(data, repeatRows=1)
    style = [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DDE5EA")),
             ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#B8C2CA")),
             ("VALIGN", (0, 0), (-1, -1), "TOP")]
    tints = {COMPLIANT: "#D6F0E0", PENDING: "#FBEBC8", NON_COMPLIANT: "#F9D7D3"}
    for i, r in enumerate(rows, 1):
        for j, v in enumerate(r):
            if v in tints:
                style.append(("BACKGROUND", (j, i), (j, i), colors.HexColor(tints[v])))
    table.setStyle(TableStyle(style))
    story.append(table)
    doc.build(story)
    return buf.getvalue()
