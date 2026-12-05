"""Central configuration. Values can be overridden with environment variables."""
import os
import tempfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me")
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", f"sqlite:///{BASE_DIR / 'instance' / 'rcms.db'}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # --- Uploads (SRS: validate and sanitise uploaded files) ---
    UPLOAD_FOLDER = BASE_DIR / "uploads"
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024          # 5 MB per request
    ALLOWED_EXTENSIONS = {"csv", "xlsx", "json"}
    MAX_ROWS_PER_FILE = 50_000
    MAX_ISSUES_SHOWN = 100                         # cap detailed issues stored/shown

    # --- Security (SRS 4.C: max 5 attempts, locked for 24 hours) ---
    MAX_LOGIN_ATTEMPTS = 5
    LOCKOUT_HOURS = 24
    CSRF_ENABLED = True
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"

    # --- Business rules (SRS 4.A / 4.B) ---
    EXTENSION_DAYS = 7              # an approved extension adds one week
    EXTENSION_WINDOW_DAYS = 3       # may request only within 3 days of due date
    DUE_SOON_DAYS = 7               # reminder / dashboard window


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    CSRF_ENABLED = False
    SECRET_KEY = "test"
    UPLOAD_FOLDER = Path(tempfile.gettempdir()) / "rcms_test_uploads"
