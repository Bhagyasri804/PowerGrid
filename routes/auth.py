"""Authentication, profile, and password management routes."""

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from database import execute_db, query_one
from services.auth_service import (
    ROLE_LABELS,
    dashboard_url_for,
    get_current_user,
    is_valid_email,
    login_required,
    validate_password_strength,
)
from services.notification_service import mark_all_read, mark_read

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/")
def index():
    user = get_current_user()
    if user:
        return redirect(dashboard_url_for(user["role"]))
    return redirect(url_for("auth.login"))


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    user = get_current_user()
    if user:
        return redirect(dashboard_url_for(user["role"]))

    if request.method == "POST":
        identifier = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        next_url = request.form.get("next", "").strip()

        if not identifier or not password:
            flash("Please enter both your username/email and password.", "danger")
            return render_template("auth/login.html", identifier=identifier, next_url=next_url), 400

        row = query_one(
            """
            SELECT * FROM users
            WHERE username = ? OR email = ?
            LIMIT 1
            """,
            (identifier, identifier),
        )
        if not row or not check_password_hash(row["password_hash"], password):
            flash("Invalid username/email or password.", "danger")
            return render_template("auth/login.html", identifier=identifier, next_url=next_url), 401

        if not row["is_active"]:
            flash("Your account has been deactivated. Please contact the administrator.", "danger")
            return render_template("auth/login.html", identifier=identifier, next_url=next_url), 403

        # Regenerate session safely on login
        session.clear()
        session["user_id"] = row["id"]
        session["role"] = row["role"]
        session.permanent = bool(request.form.get("remember"))

        execute_db(
            "UPDATE users SET last_login_at = datetime('now') WHERE id = ?",
            (row["id"],),
        )
        flash(f"Welcome back, {row['full_name']} ({ROLE_LABELS.get(row['role'], row['role'])})!", "success")

        if next_url and next_url.startswith("/") and not next_url.startswith("//"):
            return redirect(next_url)
        return redirect(dashboard_url_for(row["role"]))

    next_url = request.args.get("next", "")
    return render_template("auth/login.html", identifier="", next_url=next_url)


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    session.clear()
    flash("You have been logged out securely.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    user = get_current_user()
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip()
        phone = request.form.get("phone", "").strip()

        if not full_name:
            flash("Full name is required.", "danger")
            return redirect(url_for("auth.profile"))
        if not is_valid_email(email):
            flash("Please provide a valid email address.", "danger")
            return redirect(url_for("auth.profile"))

        conflict = query_one(
            "SELECT id FROM users WHERE email = ? AND id != ?",
            (email, user["id"]),
        )
        if conflict:
            flash("That email address is already registered to another user.", "danger")
            return redirect(url_for("auth.profile"))

        execute_db(
            """
            UPDATE users
            SET full_name = ?, email = ?, phone = ?, updated_at = datetime('now')
            WHERE id = ?
            """,
            (full_name, email, phone, user["id"]),
        )
        if user["role"] == "technician":
            execute_db(
                "UPDATE technicians SET phone = ?, updated_at = datetime('now') WHERE user_id = ?",
                (phone, user["id"]),
            )
        flash("Your profile has been updated successfully.", "success")
        return redirect(url_for("auth.profile"))

    return render_template("auth/profile.html", profile_user=user)


@auth_bp.route("/change-password", methods=["GET", "POST"])
@login_required
def change_password():
    user = get_current_user()
    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        row = query_one("SELECT password_hash FROM users WHERE id = ?", (user["id"],))
        if not row or not check_password_hash(row["password_hash"], current_password):
            flash("Current password is incorrect.", "danger")
            return render_template("auth/change_password.html"), 400

        err = validate_password_strength(new_password)
        if err:
            flash(err, "danger")
            return render_template("auth/change_password.html"), 400

        if new_password != confirm_password:
            flash("New password and confirmation do not match.", "danger")
            return render_template("auth/change_password.html"), 400

        execute_db(
            "UPDATE users SET password_hash = ?, updated_at = datetime('now') WHERE id = ?",
            (generate_password_hash(new_password), user["id"]),
        )
        flash("Password updated successfully.", "success")
        return redirect(url_for("auth.profile"))

    return render_template("auth/change_password.html")


@auth_bp.route("/notifications/<int:notification_id>/read", methods=["POST"])
@login_required
def read_notification(notification_id: int):
    user = get_current_user()
    mark_read(notification_id, user["id"])
    next_url = request.form.get("next", "")
    if next_url and next_url.startswith("/") and not next_url.startswith("//"):
        return redirect(next_url)
    return redirect(request.referrer or dashboard_url_for(user["role"]))


@auth_bp.route("/notifications/read-all", methods=["POST"])
@login_required
def read_all_notifications():
    user = get_current_user()
    mark_all_read(user["id"])
    flash("All notifications marked as read.", "success")
    return redirect(request.referrer or dashboard_url_for(user["role"]))
