"""MODULE 2 - Data intake & validation (pandas).

Pipeline for every submission, whatever the channel (portal form, file, API):

    raw bytes / records  ->  DataFrame  ->  standardise  ->  validate(rules)  ->  ValidationSummary

Nothing here touches the database or Flask, so it is easy to unit test.
"""
import io
import json
import re
import zipfile
from dataclasses import dataclass, field

import pandas as pd

from services.rules import all_fields  # noqa: F401  (re-exported for convenience)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DATE_FORMATS = {"date": "%Y-%m-%d", "month": "%Y-%m"}


class UploadError(Exception):
    """Raised for unreadable / empty / unsupported files. Message is safe to show to users."""


@dataclass
class ValidationSummary:
    records_read: int = 0
    missing_fields: int = 0          # count of missing mandatory values
    format_errors: int = 0           # count of format / range / allowed-value errors
    missing_columns: list = field(default_factory=list)
    issues: list = field(default_factory=list)   # [{"row","column","problem","value"}]
    issues_truncated: bool = False

    @property
    def is_valid(self) -> bool:
        return self.records_read > 0 and self.missing_fields == 0 and self.format_errors == 0

    def to_dict(self) -> dict:
        return {
            "records_read": self.records_read,
            "missing_fields": self.missing_fields,
            "format_errors": self.format_errors,
            "missing_columns": self.missing_columns,
            "issues": self.issues,
            "issues_truncated": self.issues_truncated,
            "is_valid": self.is_valid,
        }


# ------------------------------------------------------------------ reading
def normalise_column(name) -> str:
    """'Plant ID ' -> 'plant_id' so users' headers need not match exactly."""
    return re.sub(r"[^0-9a-z]+", "_", str(name).strip().lower()).strip("_")


def read_dataframe(data: bytes, filename: str, allowed_ext=("csv", "xlsx", "json"), max_rows=50_000) -> pd.DataFrame:
    """Parse an uploaded file into a DataFrame of strings.
    Every failure mode becomes a friendly UploadError (SRS: never crash on bad files)."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in allowed_ext:
        raise UploadError(f"Unsupported file type '.{ext}'. Upload one of: {', '.join(allowed_ext)}.")
    if not data or not data.strip():
        raise UploadError("The file is empty.")

    try:
        if ext == "xlsx":
            if not data.startswith(b"PK") or not zipfile.is_zipfile(io.BytesIO(data)):
                raise UploadError("The file is not a valid Excel (.xlsx) workbook.")
            df = pd.read_excel(io.BytesIO(data), dtype=str, engine="openpyxl")
        elif ext == "csv":
            text = _decode(data)
            df = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
        else:  # json
            df = _json_to_df(_decode(data))
    except UploadError:
        raise
    except (pd.errors.EmptyDataError, pd.errors.ParserError, ValueError, KeyError,
            zipfile.BadZipFile, OSError) as exc:
        raise UploadError(f"The file could not be read ({type(exc).__name__}). "
                          "Check that it is a well-formed, non-corrupt file.") from exc

    if df.empty or df.shape[1] == 0:
        raise UploadError("The file has a header but no data rows.")
    if len(df) > max_rows:
        raise UploadError(f"The file has {len(df):,} rows; the limit is {max_rows:,}.")
    return df


def _decode(data: bytes) -> str:
    if b"\x00" in data:
        raise UploadError("The file looks like a binary file, not text.")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise UploadError("The file's text encoding is not supported. Save it as UTF-8.")


def _json_to_df(text: str) -> pd.DataFrame:
    obj = json.loads(text)
    if isinstance(obj, dict):
        obj = obj.get("records", [obj])         # {"records":[...]} or a single record
    if not isinstance(obj, list) or not obj or not all(isinstance(r, dict) for r in obj):
        raise UploadError("JSON must be a list of records (objects) or {\"records\": [...]}.")
    return pd.DataFrame(obj).astype("string")


def dataframe_from_records(records: list) -> pd.DataFrame:
    """Portal form / API input -> DataFrame (same path as files afterwards)."""
    if not records:
        raise UploadError("No records were supplied.")
    return pd.DataFrame(records).astype("string")


# ------------------------------------------------------------- standardising
def standardise(df: pd.DataFrame) -> pd.DataFrame:
    """Common schema: clean column names, trim whitespace, blanks -> NA, drop empty rows.
    The original index is kept so issue row numbers match the user's file (row = index + 2)."""
    out = df.copy()
    out.columns = [normalise_column(c) for c in out.columns]
    out = out.loc[:, ~out.columns.duplicated()]
    out = out.astype("string").apply(lambda s: s.str.strip())
    out = out.replace(r"^\s*$", pd.NA, regex=True)
    return out.dropna(how="all")


# ----------------------------------------------------------------- validating
def _type_ok(series: pd.Series, typ: str) -> pd.Series:
    """Boolean Series: True where a (non-null) value matches the declared type."""
    s = series.astype(object)
    if typ in ("number", "integer"):
        nums = pd.to_numeric(s, errors="coerce")
        ok = nums.notna()
        if typ == "integer":
            ok &= (nums % 1 == 0)
        return ok.fillna(False).astype(bool)
    if typ in DATE_FORMATS:
        return pd.to_datetime(s, format=DATE_FORMATS[typ], errors="coerce").notna()
    if typ == "email":
        return series.str.match(EMAIL_RE).fillna(False).astype(bool)
    return pd.Series(True, index=series.index)      # "text": anything goes


def validate_dataframe(raw_df: pd.DataFrame, rules: dict, max_issues: int = 100) -> ValidationSummary:
    """Apply a requirement's rules to a DataFrame and summarise the problems found."""
    df = standardise(raw_df)
    summary = ValidationSummary(records_read=len(df))

    def add_issue(idx, col, problem, value=None):
        if len(summary.issues) >= max_issues:
            summary.issues_truncated = True
            return
        row = None if idx is None else int(idx) + 2          # +2: header row + 1-based
        summary.issues.append({"row": row, "column": col, "problem": problem,
                               "value": None if value is None or pd.isna(value) else str(value)[:60]})

    # 1. Mandatory fields present and non-blank
    for col in rules.get("mandatory_fields", []):
        if col not in df.columns:
            summary.missing_columns.append(col)
            summary.missing_fields += len(df)
            add_issue(None, col, "Required column is missing from the submission")
            continue
        missing = df[col].isna()
        summary.missing_fields += int(missing.sum())
        for idx in df.index[missing]:
            add_issue(idx, col, "Required value is missing")

    # 2. Format / type checks (only on values that are present)
    for col, typ in rules.get("types", {}).items():
        if col not in df.columns:
            continue
        bad = df[col].notna() & ~_type_ok(df[col], typ)
        summary.format_errors += int(bad.sum())
        for idx in df.index[bad]:
            hint = {"date": "YYYY-MM-DD", "month": "YYYY-MM"}.get(typ, typ)
            add_issue(idx, col, f"Not a valid {hint} value", df.at[idx, col])

    # 3. Allowed numeric ranges
    for col, lim in rules.get("ranges", {}).items():
        if col not in df.columns:
            continue
        nums = pd.to_numeric(df[col].astype(object), errors="coerce")
        bad = (nums.notna() & ((nums < lim["min"]) | (nums > lim["max"]))).fillna(False).astype(bool)
        summary.format_errors += int(bad.sum())
        for idx in df.index[bad]:
            add_issue(idx, col, f"Outside allowed range {lim['min']:g} to {lim['max']:g}", df.at[idx, col])

    # 4. Allowed value lists (case-insensitive)
    for col, options in rules.get("allowed", {}).items():
        if col not in df.columns:
            continue
        lowered = {o.lower() for o in options}
        bad = (df[col].notna() & ~df[col].str.lower().isin(lowered)).fillna(False).astype(bool)
        summary.format_errors += int(bad.sum())
        for idx in df.index[bad]:
            add_issue(idx, col, f"Not one of: {', '.join(options)}", df.at[idx, col])

    return summary
