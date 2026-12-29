import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
INSTANCE_DIR = BASE_DIR / "instance"


class Config:
    """Base configuration for PowerGrid."""

    APP_NAME = "PowerGrid"
    APP_TAGLINE = "Smart Electricity Management System"
    SECRET_KEY = os.environ.get("POWERGRID_SECRET_KEY") or secrets.token_hex(32)
    DATABASE_PATH = os.environ.get(
        "POWERGRID_DB_PATH", str(INSTANCE_DIR / "powergrid.db")
    )

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("POWERGRID_COOKIE_SECURE", "0") == "1"
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 8  # 8 hours

    CURRENCY_SYMBOL = os.environ.get("POWERGRID_CURRENCY_SYMBOL", "₹")
    CURRENCY_PDF_PREFIX = os.environ.get("POWERGRID_CURRENCY_PDF_PREFIX", "Rs. ")

    DEFAULT_PAGE_SIZE = 10
    DUE_DAYS = 15
    CSRF_ENABLED = True
    WTF_CSRF_ENABLED = True
    MAX_CONTENT_LENGTH = 4 * 1024 * 1024  # 4 MB


class DevelopmentConfig(Config):
    DEBUG = True
    SECRET_KEY = os.environ.get("POWERGRID_SECRET_KEY", "powergrid-dev-local-secret-change-in-prod")


class ProductionConfig(Config):
    DEBUG = False
    SESSION_COOKIE_SECURE = True


class TestingConfig(Config):
    TESTING = True
    DEBUG = False
    SECRET_KEY = "powergrid-test-secret-key"
    CSRF_ENABLED = True
    WTF_CSRF_ENABLED = True


CONFIG_MAP = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
}
