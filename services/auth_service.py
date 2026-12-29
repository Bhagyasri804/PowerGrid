"""Authentication, CSRF protection, and role-based access control helpers."""

import hmac
import re
import secrets
from functools import wraps
from flask import abort, current_app, flash, g, redirect, request, session, url_for

from database import query_one

ROLE_DASHBOARD_MAP = {
    "admin": "admin.dashboard",
    "technician": "technician.dashboard",
    "consumer": "consumer.dashboard",
    "billing_officer": "billing.dashboard",
}

ROLE_LABELS = {
    "admin": "Administrator",
    "technician": "Technician",
    "consumer": "Consumer",
    "billing_officer": "Billing Officer",
}

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def get_csrf_token() -> str:
    """Return existing session CSRF token or generate a new one."""
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_hex(32)
        session["_csrf_token"] = token
    return token


def validate_csrf() -> None:
    """Validate CSRF token on state-changing HTTP requests."""
    if not current_app.config.get("CSRF_ENABLED", True):
        return
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return
    session_token = session.get("_csrf_token", "")
    submitted_token = (
        request.form.get("csrf_token")
        or request.headers.get("X-CSRF-Token")
        or request.headers.get("X-CSRFToken")
        or ""
    )
    if not session_token or not submitted_token:
        abort(403, description="Invalid or missing CSRF token. Please refresh and try again.")
    if not hmac.compare_digest(str(session_token), str(submitted_token)):
        abort(403, description="Invalid or expired CSRF token. Please refresh and try again.")


def get_current_user():
    """Load the currently authenticated user row (or None)."""
    if hasattr(g, "_current_user"):
        return g._current_user
    user_id = session.get("user_id")
    if not user_id:
        g._current_user = None
        return None
    user = query_one(
        """
        SELECT id, username, email, full_name, phone, role, is_active,
               last_login_at, created_at, updated_at
        FROM users
        WHERE id = ?
        """,
        (user_id,),
    )
    if not user or not user["is_active"]:
        session.clear()
        g._current_user = None
        return None
    g._current_user = user
    return user


def get_current_consumer():
    """Return the consumers row for the logged-in consumer user."""
    user = get_current_user()
    if not user or user["role"] != "consumer":
        return None
    return query_one("SELECT * FROM consumers WHERE user_id = ?", (user["id"],))


def get_current_technician():
    """Return the technicians row for the logged-in technician user."""
    user = get_current_user()
    if not user or user["role"] != "technician":
        return None
    return query_one("SELECT * FROM technicians WHERE user_id = ?", (user["id"],))


def dashboard_url_for(role: str) -> str:
    endpoint = ROLE_DASHBOARD_MAP.get(role, "auth.login")
    return url_for(endpoint)


def login_required(view):
    """Require an authenticated active user session."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = get_current_user()
        if not user:
            flash("Please log in to access this page.", "warning")
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def roles_required(*allowed_roles):
    """Require an authenticated user belonging to one of allowed_roles."""
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = get_current_user()
            if not user:
                flash("Please log in to continue.", "warning")
                return redirect(url_for("auth.login", next=request.path))
            if user["role"] not in allowed_roles:
                abort(403, description="You do not have permission to access this resource.")
            return view(*args, **kwargs)
        return wrapped
    return decorator


def is_valid_email(value: str) -> bool:
    return bool(value and EMAIL_RE.match(value.strip()))


def is_valid_billing_period(value: str) -> bool:
    return bool(value and PERIOD_RE.match(value.strip()))


def validate_password_strength(password: str) -> str | None:
    """Return an error message if password does not meet policy, else None."""
    if not password or len(password) < 6:
        return "Password must be at least 6 characters long."
    return None
