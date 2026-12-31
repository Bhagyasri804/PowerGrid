"""Admin Dashboard routes covering consumers, technicians, grid, billing, complaints, and reports."""

import json
import secrets
from datetime import date
from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from database import execute_db, get_db, paginate_query, query_all, query_one
from services.analytics_service import (
    chart_complaint_statuses,
    chart_connection_categories,
    chart_highest_consumption,
    chart_monthly_billing_collections,
    chart_monthly_consumption,
    chart_monthly_revenue,
    chart_paid_vs_unpaid_bills,
    chart_technician_assignment_status,
    get_admin_kpis,
    get_complaint_status_report,
    get_consumer_growth_report,
    get_monthly_consumption_report,
    get_monthly_revenue_report,
    get_technician_performance_report,
)
from services.auth_service import (
    get_current_user,
    is_valid_email,
    roles_required,
    validate_password_strength,
)
from services.billing_service import (
    BillingError,
    get_bill_with_details,
    parse_slabs,
    refresh_overdue_bills,
)
from services.notification_service import create_notification

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

SERVICE_AREAS = ["North Zone", "Central Zone", "South Zone", "East Zone", "West Zone"]
CATEGORIES = ["residential", "commercial", "industrial", "agricultural"]
MAINT_STATUSES = ["Pending", "Assigned", "In Progress", "Completed", "Rejected"]
COMPLAINT_STATUSES = ["Pending", "Assigned", "In Progress", "Resolved", "Closed", "Rejected"]
CONSUMER_STATUS_BADGES = {
    "active": ("success", "bi-check-circle-fill"),
    "inactive": ("danger", "bi-x-circle-fill"),
    "suspended": ("danger", "bi-slash-circle-fill"),
}


def _consumer_status_badge(status) -> tuple[str, str, str]:
    """Return (badge_variant, icon_class, label) for a consumer status."""
    raw = str(status or "").strip()
    key = raw.lower()
    if not key:
        return ("secondary", "bi-question-circle", "Unknown")
    variant, icon = CONSUMER_STATUS_BADGES.get(key, ("secondary", "bi-question-circle"))
    return (variant, icon, raw.title())


def _billing_officers():
    return query_all(
        "SELECT id, full_name, username FROM users WHERE role = 'billing_officer' AND is_active = 1 ORDER BY full_name"
    )


def _active_technicians():
    return query_all(
        """
        SELECT t.id, t.employee_code, t.service_area, t.specialization, u.full_name, u.id AS user_id
        FROM technicians t
        JOIN users u ON u.id = t.user_id
        WHERE t.status = 'active' AND u.is_active = 1
        ORDER BY u.full_name
        """
    )


@admin_bp.route("/")
@admin_bp.route("/dashboard")
@roles_required("admin")
def dashboard():
    refresh_overdue_bills()
    kpis = get_admin_kpis()
    recent_complaints = query_all(
        """
        SELECT cmp.*, con.consumer_code, u.full_name AS consumer_name,
               tu.full_name AS technician_name
        FROM complaints cmp
        JOIN consumers con ON con.id = cmp.consumer_id
        JOIN users u ON u.id = con.user_id
        LEFT JOIN technicians t ON t.id = cmp.assigned_technician_id
        LEFT JOIN users tu ON tu.id = t.user_id
        ORDER BY cmp.created_at DESC
        LIMIT 6
        """
    )
    recent_bills = query_all(
        """
        SELECT b.*, con.consumer_code, u.full_name AS consumer_name, c.connection_number
        FROM bills b
        JOIN consumers con ON con.id = b.consumer_id
        JOIN users u ON u.id = con.user_id
        JOIN connections c ON c.id = b.connection_id
        ORDER BY b.created_at DESC
        LIMIT 6
        """
    )
    recent_activity = query_all(
        """
        SELECT 'consumer' AS activity_type,
               con.id AS ref_id,
               'New consumer registered: ' || u.full_name || ' (' || con.consumer_code || ')' AS description,
               con.created_at AS activity_time
        FROM consumers con
        JOIN users u ON u.id = con.user_id

        UNION ALL

        SELECT 'payment' AS activity_type,
               p.id AS ref_id,
               'Payment ' || p.receipt_number || ' (' || p.status || ') from ' || u.full_name AS description,
               p.created_at AS activity_time
        FROM payments p
        JOIN consumers con ON con.id = p.consumer_id
        JOIN users u ON u.id = con.user_id

        UNION ALL

        SELECT 'complaint' AS activity_type,
               cmp.id AS ref_id,
               'Complaint ' || cmp.complaint_code || ' (' || cmp.status || '): ' || cmp.subject AS description,
               cmp.created_at AS activity_time
        FROM complaints cmp

        UNION ALL

        SELECT 'bill' AS activity_type,
               b.id AS ref_id,
               'Bill ' || b.bill_number || ' (' || b.status || ') for ' || u.full_name AS description,
               b.created_at AS activity_time
        FROM bills b
        JOIN consumers con ON con.id = b.consumer_id
        JOIN users u ON u.id = con.user_id

        ORDER BY activity_time DESC, ref_id DESC
        LIMIT 5
        """
    )
    charts = {
        "monthly_consumption": chart_monthly_consumption(),
        "monthly_revenue": chart_monthly_revenue(),
        "paid_vs_unpaid": chart_paid_vs_unpaid_bills(),
        "connection_categories": chart_connection_categories(),
        "complaint_statuses": chart_complaint_statuses(),
        "technician_status": chart_technician_assignment_status(),
        "billing_collections": chart_monthly_billing_collections(),
        "highest_consumption": chart_highest_consumption(limit=6),
    }
    return render_template(
        "admin/dashboard.html",
        kpis=kpis,
        recent_complaints=recent_complaints,
        recent_bills=recent_bills,
        recent_activity=recent_activity,
        charts=charts,
    )


@admin_bp.route("/api/charts")
@roles_required("admin")
def api_charts():
    return jsonify(
        {
            "monthly_consumption": chart_monthly_consumption(),
            "monthly_revenue": chart_monthly_revenue(),
            "paid_vs_unpaid": chart_paid_vs_unpaid_bills(),
            "connection_categories": chart_connection_categories(),
            "complaint_statuses": chart_complaint_statuses(),
            "technician_status": chart_technician_assignment_status(),
            "billing_collections": chart_monthly_billing_collections(),
            "highest_consumption": chart_highest_consumption(limit=8),
        }
    )


# ─── Consumer Management ──────────────────────────────────────────────────────

@admin_bp.route("/consumers")
@roles_required("admin")
def consumers():
    search = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip()
    status = request.args.get("status", "").strip()
    sort = request.args.get("sort", "").strip().lower()
    page = request.args.get("page", 1, type=int)

    sort_options = {
        "name_asc": "u.full_name COLLATE NOCASE ASC, con.id ASC",
        "name_desc": "u.full_name COLLATE NOCASE DESC, con.id DESC",
    }
    if sort not in sort_options:
        sort = ""
    order_by_sql = sort_options.get(sort, "con.created_at DESC, con.id DESC")

    clauses = ["1=1"]
    params = []
    if search:
        like = f"%{search.lower()}%"
        clauses.append(
            "(LOWER(u.full_name) LIKE ? OR LOWER(u.email) LIKE ? OR LOWER(u.username) LIKE ? "
            "OR LOWER(con.consumer_code) LIKE ? OR LOWER(con.service_area) LIKE ? OR CAST(con.id AS TEXT) = ?)"
        )
        params.extend([like, like, like, like, like, search])
    if category in CATEGORIES:
        clauses.append("con.connection_category = ?")
        params.append(category)
    if status in ("active", "inactive", "suspended"):
        clauses.append("con.status = ?")
        params.append(status)

    where_sql = " AND ".join(clauses)
    has_filters = len(clauses) > 1
    pagination = paginate_query(
        select_sql=f"""
            SELECT con.*, u.username, u.full_name, u.email, u.phone, u.is_active,
                   bo.full_name AS billing_officer_name,
                   (SELECT COUNT(*) FROM connections c WHERE c.consumer_id = con.id) AS connection_count
            FROM consumers con
            JOIN users u ON u.id = con.user_id
            LEFT JOIN users bo ON bo.id = con.assigned_billing_officer_id
            WHERE {where_sql}
            ORDER BY {order_by_sql}
        """,
        count_sql=f"""
            SELECT COUNT(*) FROM consumers con
            JOIN users u ON u.id = con.user_id
            WHERE {where_sql}
        """,
        params=tuple(params),
        page=page,
    )
    total_consumers = (
        query_one("SELECT COUNT(*) AS cnt FROM consumers")["cnt"]
        if has_filters
        else pagination.total
    )
    return render_template(
        "admin/consumers.html",
        pagination=pagination,
        total_consumers=total_consumers,
        has_filters=has_filters,
        search=search,
        category=category,
        status=status,
        sort=sort,
        categories=CATEGORIES,
        consumer_status_badge=_consumer_status_badge,
    )


@admin_bp.route("/consumers/new", methods=["GET", "POST"])
@roles_required("admin")
def consumer_create():
    officers = _billing_officers()
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        address = request.form.get("address", "").strip()
        city = request.form.get("city", "").strip()
        state = request.form.get("state", "").strip()
        postal_code = request.form.get("postal_code", "").strip()
        service_area = request.form.get("service_area", "Central Zone").strip()
        id_proof = request.form.get("id_proof_number", "").strip()
        category = request.form.get("connection_category", "residential").strip()
        status = request.form.get("status", "active").strip()
        officer_id = request.form.get("assigned_billing_officer_id") or None

        errors = []
        if not full_name or not username or not address:
            errors.append("Full name, username, and address are required.")
        if not is_valid_email(email):
            errors.append("A valid email address is required.")
        pwd_err = validate_password_strength(password)
        if pwd_err:
            errors.append(pwd_err)
        if category not in CATEGORIES:
            errors.append("Invalid connection category.")
        if status not in ("active", "inactive", "suspended"):
            errors.append("Invalid consumer status.")
        if query_one("SELECT id FROM users WHERE username = ? OR email = ?", (username, email)):
            errors.append("Username or email is already in use.")

        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template(
                "admin/consumer_form.html",
                consumer=None,
                form_data=request.form,
                officers=officers,
                areas=SERVICE_AREAS,
                categories=CATEGORIES,
            ), 400

        db = get_db()
        uid = db.execute(
            """
            INSERT INTO users (username, email, password_hash, full_name, phone, role, is_active)
            VALUES (?, ?, ?, ?, ?, 'consumer', ?)
            """,
            (username, email, generate_password_hash(password), full_name, phone, 1 if status == "active" else 0),
        ).lastrowid
        con_code = f"CON-{secrets.randbelow(8999) + 1000}"
        while db.execute("SELECT 1 FROM consumers WHERE consumer_code = ?", (con_code,)).fetchone():
            con_code = f"CON-{secrets.randbelow(89999) + 10000}"
        cid = db.execute(
            """
            INSERT INTO consumers (
                user_id, consumer_code, address, city, state, postal_code,
                service_area, id_proof_number, connection_category, status,
                assigned_billing_officer_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (uid, con_code, address, city, state, postal_code, service_area, id_proof, category, status,
             int(officer_id) if officer_id else None),
        ).lastrowid
        db.commit()

        create_notification(
            uid,
            "Welcome to PowerGrid",
            f"Your consumer account ({con_code}) has been created. Log in to view your connection and bills.",
            "system",
            "/consumer/dashboard",
        )
        flash(f"Consumer {full_name} ({con_code}) added successfully.", "success")
        return redirect(url_for("admin.consumer_detail", consumer_id=cid))

    return render_template(
        "admin/consumer_form.html",
        consumer=None,
        form_data={},
        officers=officers,
        areas=SERVICE_AREAS,
        categories=CATEGORIES,
    )


@admin_bp.route("/consumers/<int:consumer_id>")
@roles_required("admin")
def consumer_detail(consumer_id: int):
    consumer = query_one(
        """
        SELECT con.*, u.username, u.full_name, u.email, u.phone, u.is_active, u.last_login_at,
               bo.full_name AS billing_officer_name
        FROM consumers con
        JOIN users u ON u.id = con.user_id
        LEFT JOIN users bo ON bo.id = con.assigned_billing_officer_id
        WHERE con.id = ?
        """,
        (consumer_id,),
    )
    if not consumer:
        flash("Consumer not found.", "warning")
        return redirect(url_for("admin.consumers"))

    conns = query_all(
        """
        SELECT c.*, t.name AS tariff_name, m.meter_number, m.current_reading, m.status AS meter_status
        FROM connections c
        JOIN tariffs t ON t.id = c.tariff_id
        LEFT JOIN meters m ON m.connection_id = c.id
        WHERE c.consumer_id = ?
        """,
        (consumer_id,),
    )
    bills = query_all(
        "SELECT * FROM bills WHERE consumer_id = ? ORDER BY billing_period DESC LIMIT 12",
        (consumer_id,),
    )
    payments = query_all(
        """
        SELECT p.*, b.bill_number
        FROM payments p
        JOIN bills b ON b.id = p.bill_id
        WHERE p.consumer_id = ?
        ORDER BY p.payment_date DESC LIMIT 12
        """,
        (consumer_id,),
    )
    complaints = query_all(
        "SELECT * FROM complaints WHERE consumer_id = ? ORDER BY created_at DESC LIMIT 10",
        (consumer_id,),
    )
    consumption_chart = chart_monthly_consumption(consumer_id=consumer_id)
    return render_template(
        "admin/consumer_detail.html",
        consumer=consumer,
        connections=conns,
        bills=bills,
        payments=payments,
        complaints=complaints,
        consumption_chart=consumption_chart,
    )


@admin_bp.route("/consumers/<int:consumer_id>/edit", methods=["GET", "POST"])
@roles_required("admin")
def consumer_edit(consumer_id: int):
    consumer = query_one(
        """
        SELECT con.*, u.username, u.full_name, u.email, u.phone, u.is_active
        FROM consumers con
        JOIN users u ON u.id = con.user_id
        WHERE con.id = ?
        """,
        (consumer_id,),
    )
    if not consumer:
        flash("Consumer not found.", "warning")
        return redirect(url_for("admin.consumers"))

    officers = _billing_officers()
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip()
        phone = request.form.get("phone", "").strip()
        address = request.form.get("address", "").strip()
        city = request.form.get("city", "").strip()
        state = request.form.get("state", "").strip()
        postal_code = request.form.get("postal_code", "").strip()
        service_area = request.form.get("service_area", "Central Zone").strip()
        id_proof = request.form.get("id_proof_number", "").strip()
        category = request.form.get("connection_category", "residential").strip()
        status = request.form.get("status", "active").strip()
        officer_id = request.form.get("assigned_billing_officer_id") or None
        new_password = request.form.get("password", "").strip()

        if not full_name or not address or not is_valid_email(email):
            flash("Valid full name, email, and address are required.", "danger")
            return render_template(
                "admin/consumer_form.html",
                consumer=consumer,
                form_data=request.form,
                officers=officers,
                areas=SERVICE_AREAS,
                categories=CATEGORIES,
            ), 400

        conflict = query_one(
            "SELECT id FROM users WHERE email = ? AND id != ?",
            (email, consumer["user_id"]),
        )
        if conflict:
            flash("That email is already assigned to another account.", "danger")
            return render_template(
                "admin/consumer_form.html",
                consumer=consumer,
                form_data=request.form,
                officers=officers,
                areas=SERVICE_AREAS,
                categories=CATEGORIES,
            ), 400

        db = get_db()
        is_active = 1 if status == "active" else 0
        if new_password:
            pwd_err = validate_password_strength(new_password)
            if pwd_err:
                flash(pwd_err, "danger")
                return render_template(
                    "admin/consumer_form.html",
                    consumer=consumer,
                    form_data=request.form,
                    officers=officers,
                    areas=SERVICE_AREAS,
                    categories=CATEGORIES,
                ), 400
            db.execute(
                """
                UPDATE users SET full_name = ?, email = ?, phone = ?, is_active = ?,
                    password_hash = ?, updated_at = datetime('now')
                WHERE id = ?
                """,
                (full_name, email, phone, is_active, generate_password_hash(new_password), consumer["user_id"]),
            )
        else:
            db.execute(
                """
                UPDATE users SET full_name = ?, email = ?, phone = ?, is_active = ?,
                    updated_at = datetime('now')
                WHERE id = ?
                """,
                (full_name, email, phone, is_active, consumer["user_id"]),
            )
        db.execute(
            """
            UPDATE consumers
            SET address = ?, city = ?, state = ?, postal_code = ?, service_area = ?,
                id_proof_number = ?, connection_category = ?, status = ?,
                assigned_billing_officer_id = ?, updated_at = datetime('now')
            WHERE id = ?
            """,
            (address, city, state, postal_code, service_area, id_proof, category, status,
             int(officer_id) if officer_id else None, consumer_id),
        )
        db.commit()
        flash("Consumer details updated successfully.", "success")
        return redirect(url_for("admin.consumer_detail", consumer_id=consumer_id))

    return render_template(
        "admin/consumer_form.html",
        consumer=consumer,
        form_data=dict(consumer),
        officers=officers,
        areas=SERVICE_AREAS,
        categories=CATEGORIES,
    )


@admin_bp.route("/consumers/<int:consumer_id>/delete", methods=["POST"])
@roles_required("admin")
def consumer_delete(consumer_id: int):
    consumer = query_one("SELECT user_id, consumer_code FROM consumers WHERE id = ?", (consumer_id,))
    if not consumer:
        flash("Consumer not found.", "warning")
        return redirect(url_for("admin.consumers"))
    # Deleting user cascades to consumer, connections, meters, bills, payments, complaints, notifications.
    execute_db("DELETE FROM users WHERE id = ?", (consumer["user_id"],))
    flash(f"Consumer {consumer['consumer_code']} and linked records were deleted.", "success")
    return redirect(url_for("admin.consumers"))


# ─── Technician Management ────────────────────────────────────────────────────

@admin_bp.route("/technicians")
@roles_required("admin")
def technicians():
    search = request.args.get("q", "").strip()
    area = request.args.get("area", "").strip()
    status = request.args.get("status", "").strip()
    page = request.args.get("page", 1, type=int)

    clauses = ["1=1"]
    params = []
    if search:
        like = f"%{search}%"
        clauses.append("(u.full_name LIKE ? OR u.email LIKE ? OR t.employee_code LIKE ? OR t.specialization LIKE ?)")
        params.extend([like, like, like, like])
    if area:
        clauses.append("t.service_area = ?")
        params.append(area)
    if status in ("active", "inactive"):
        clauses.append("t.status = ?")
        params.append(status)

    where_sql = " AND ".join(clauses)
    pagination = paginate_query(
        select_sql=f"""
            SELECT t.*, u.full_name, u.username, u.email, u.is_active,
                   (SELECT COUNT(*) FROM maintenance_records m WHERE m.technician_id = t.id AND m.status IN ('Pending','Assigned','In Progress')) AS open_tasks,
                   (SELECT COUNT(*) FROM maintenance_records m WHERE m.technician_id = t.id AND m.status = 'Completed') AS completed_tasks
            FROM technicians t
            JOIN users u ON u.id = t.user_id
            WHERE {where_sql}
            ORDER BY t.created_at DESC
        """,
        count_sql=f"""
            SELECT COUNT(*) FROM technicians t
            JOIN users u ON u.id = t.user_id
            WHERE {where_sql}
        """,
        params=tuple(params),
        page=page,
    )
    return render_template(
        "admin/technicians.html",
        pagination=pagination,
        search=search,
        area=area,
        status=status,
        areas=SERVICE_AREAS,
    )


@admin_bp.route("/technicians/new", methods=["GET", "POST"])
@roles_required("admin")
def technician_create():
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        specialization = request.form.get("specialization", "General Maintenance").strip()
        service_area = request.form.get("service_area", "Central Zone").strip()
        hired_date = request.form.get("hired_date", date.today().isoformat()).strip()

        errors = []
        if not full_name or not username:
            errors.append("Full name and username are required.")
        if not is_valid_email(email):
            errors.append("Valid email is required.")
        pwd_err = validate_password_strength(password)
        if pwd_err:
            errors.append(pwd_err)
        if query_one("SELECT id FROM users WHERE username = ? OR email = ?", (username, email)):
            errors.append("Username or email is already taken.")

        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template(
                "admin/technician_form.html", technician=None, form_data=request.form, areas=SERVICE_AREAS
            ), 400

        db = get_db()
        uid = db.execute(
            """
            INSERT INTO users (username, email, password_hash, full_name, phone, role, is_active)
            VALUES (?, ?, ?, ?, ?, 'technician', 1)
            """,
            (username, email, generate_password_hash(password), full_name, phone),
        ).lastrowid
        emp_code = f"EMP-TECH-{secrets.randbelow(899) + 100}"
        while db.execute("SELECT 1 FROM technicians WHERE employee_code = ?", (emp_code,)).fetchone():
            emp_code = f"EMP-TECH-{secrets.randbelow(8999) + 1000}"
        tid = db.execute(
            """
            INSERT INTO technicians (user_id, employee_code, specialization, service_area, phone, status, hired_date)
            VALUES (?, ?, ?, ?, ?, 'active', ?)
            """,
            (uid, emp_code, specialization, service_area, phone, hired_date),
        ).lastrowid
        db.execute(
            """
            INSERT INTO service_assignments (technician_id, service_area, assignment_type, status, assigned_by, notes)
            VALUES (?, ?, 'area_coverage', 'active', ?, ?)
            """,
            (tid, service_area, get_current_user()["id"], f"Initial coverage assigned to {service_area}."),
        )
        db.commit()
        flash(f"Technician {full_name} ({emp_code}) registered successfully.", "success")
        return redirect(url_for("admin.technician_detail", technician_id=tid))

    return render_template("admin/technician_form.html", technician=None, form_data={}, areas=SERVICE_AREAS)


@admin_bp.route("/technicians/<int:technician_id>")
@roles_required("admin")
def technician_detail(technician_id: int):
    tech = query_one(
        """
        SELECT t.*, u.username, u.full_name, u.email, u.is_active, u.last_login_at
        FROM technicians t
        JOIN users u ON u.id = t.user_id
        WHERE t.id = ?
        """,
        (technician_id,),
    )
    if not tech:
        flash("Technician not found.", "warning")
        return redirect(url_for("admin.technicians"))

    assignments = query_all(
        """
        SELECT sa.*, con.consumer_code, u.full_name AS consumer_name
        FROM service_assignments sa
        LEFT JOIN consumers con ON con.id = sa.consumer_id
        LEFT JOIN users u ON u.id = con.user_id
        WHERE sa.technician_id = ?
        ORDER BY sa.created_at DESC
        """,
        (technician_id,),
    )
    tasks = query_all(
        """
        SELECT m.*, con.consumer_code, u.full_name AS consumer_name
        FROM maintenance_records m
        LEFT JOIN consumers con ON con.id = m.consumer_id
        LEFT JOIN users u ON u.id = con.user_id
        WHERE m.technician_id = ?
        ORDER BY m.created_at DESC
        LIMIT 20
        """,
        (technician_id,),
    )
    consumers_list = query_all(
        """
        SELECT con.id, con.consumer_code, con.service_area, u.full_name
        FROM consumers con
        JOIN users u ON u.id = con.user_id
        WHERE con.status = 'active'
        ORDER BY u.full_name
        """
    )
    return render_template(
        "admin/technician_detail.html",
        technician=tech,
        assignments=assignments,
        tasks=tasks,
        consumers=consumers_list,
        areas=SERVICE_AREAS,
    )


@admin_bp.route("/technicians/<int:technician_id>/edit", methods=["GET", "POST"])
@roles_required("admin")
def technician_edit(technician_id: int):
    tech = query_one(
        """
        SELECT t.*, u.username, u.full_name, u.email, u.is_active
        FROM technicians t
        JOIN users u ON u.id = t.user_id
        WHERE t.id = ?
        """,
        (technician_id,),
    )
    if not tech:
        flash("Technician not found.", "warning")
        return redirect(url_for("admin.technicians"))

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip()
        phone = request.form.get("phone", "").strip()
        specialization = request.form.get("specialization", "").strip()
        service_area = request.form.get("service_area", "Central Zone").strip()
        status = request.form.get("status", "active").strip()
        hired_date = request.form.get("hired_date", tech["hired_date"]).strip()

        if not full_name or not is_valid_email(email):
            flash("Valid full name and email are required.", "danger")
            return render_template(
                "admin/technician_form.html", technician=tech, form_data=request.form, areas=SERVICE_AREAS
            ), 400
        if query_one("SELECT id FROM users WHERE email = ? AND id != ?", (email, tech["user_id"])):
            flash("Email is already in use.", "danger")
            return render_template(
                "admin/technician_form.html", technician=tech, form_data=request.form, areas=SERVICE_AREAS
            ), 400

        db = get_db()
        is_active = 1 if status == "active" else 0
        db.execute(
            "UPDATE users SET full_name = ?, email = ?, phone = ?, is_active = ?, updated_at = datetime('now') WHERE id = ?",
            (full_name, email, phone, is_active, tech["user_id"]),
        )
        db.execute(
            """
            UPDATE technicians
            SET specialization = ?, service_area = ?, phone = ?, status = ?, hired_date = ?, updated_at = datetime('now')
            WHERE id = ?
            """,
            (specialization, service_area, phone, status, hired_date, technician_id),
        )
        db.commit()
        flash("Technician updated successfully.", "success")
        return redirect(url_for("admin.technician_detail", technician_id=technician_id))

    return render_template("admin/technician_form.html", technician=tech, form_data=dict(tech), areas=SERVICE_AREAS)


@admin_bp.route("/technicians/<int:technician_id>/toggle-status", methods=["POST"])
@roles_required("admin")
def technician_toggle_status(technician_id: int):
    tech = query_one("SELECT id, user_id, status, employee_code FROM technicians WHERE id = ?", (technician_id,))
    if not tech:
        flash("Technician not found.", "warning")
        return redirect(url_for("admin.technicians"))
    new_status = "inactive" if tech["status"] == "active" else "active"
    is_active = 1 if new_status == "active" else 0
    db = get_db()
    db.execute("UPDATE technicians SET status = ?, updated_at = datetime('now') WHERE id = ?", (new_status, technician_id))
    db.execute("UPDATE users SET is_active = ?, updated_at = datetime('now') WHERE id = ?", (is_active, tech["user_id"]))
    db.commit()
    flash(f"Technician {tech['employee_code']} marked as {new_status}.", "success")
    return redirect(request.referrer or url_for("admin.technicians"))


@admin_bp.route("/technicians/<int:technician_id>/assign-area", methods=["POST"])
@roles_required("admin")
def technician_assign_area(technician_id: int):
    tech = query_one("SELECT id, user_id FROM technicians WHERE id = ?", (technician_id,))
    if not tech:
        flash("Technician not found.", "warning")
        return redirect(url_for("admin.technicians"))

    service_area = request.form.get("service_area", "").strip()
    consumer_id = request.form.get("consumer_id") or None
    assignment_type = request.form.get("assignment_type", "area_coverage").strip()
    notes = request.form.get("notes", "").strip()

    if not service_area:
        flash("Service area is required.", "danger")
        return redirect(url_for("admin.technician_detail", technician_id=technician_id))

    execute_db(
        """
        INSERT INTO service_assignments (technician_id, service_area, consumer_id, assignment_type, status, assigned_by, notes)
        VALUES (?, ?, ?, ?, 'active', ?, ?)
        """,
        (technician_id, service_area, int(consumer_id) if consumer_id else None,
         assignment_type, get_current_user()["id"], notes),
    )
    execute_db(
        "UPDATE technicians SET service_area = ?, updated_at = datetime('now') WHERE id = ?",
        (service_area, technician_id),
    )
    create_notification(
        tech["user_id"],
        f"New Service Area Assigned: {service_area}",
        f"You have been assigned {assignment_type.replace('_', ' ')} coverage in {service_area}.",
        "maintenance",
        "/technician/dashboard",
    )
    flash("Service area assignment saved.", "success")
    return redirect(url_for("admin.technician_detail", technician_id=technician_id))


# ─── Electricity Connections, Meters & Tariffs ────────────────────────────────

@admin_bp.route("/connections")
@roles_required("admin")
def connections():
    search = request.args.get("q", "").strip()
    ctype = request.args.get("type", "").strip()
    status = request.args.get("status", "").strip()
    page = request.args.get("page", 1, type=int)

    clauses = ["1=1"]
    params = []
    if search:
        like = f"%{search}%"
        clauses.append("(c.connection_number LIKE ? OR con.consumer_code LIKE ? OR u.full_name LIKE ? OR c.service_area LIKE ?)")
        params.extend([like, like, like, like])
    if ctype in CATEGORIES:
        clauses.append("c.connection_type = ?")
        params.append(ctype)
    if status in ("active", "disconnected", "pending", "suspended"):
        clauses.append("c.status = ?")
        params.append(status)

    where_sql = " AND ".join(clauses)
    pagination = paginate_query(
        select_sql=f"""
            SELECT c.*, con.consumer_code, u.full_name AS consumer_name,
                   t.name AS tariff_name, m.meter_number, m.status AS meter_status, m.current_reading
            FROM connections c
            JOIN consumers con ON con.id = c.consumer_id
            JOIN users u ON u.id = con.user_id
            JOIN tariffs t ON t.id = c.tariff_id
            LEFT JOIN meters m ON m.connection_id = c.id
            WHERE {where_sql}
            ORDER BY c.created_at DESC
        """,
        count_sql=f"""
            SELECT COUNT(*) FROM connections c
            JOIN consumers con ON con.id = c.consumer_id
            JOIN users u ON u.id = con.user_id
            WHERE {where_sql}
        """,
        params=tuple(params),
        page=page,
    )
    return render_template(
        "admin/connections.html",
        pagination=pagination,
        search=search,
        ctype=ctype,
        status=status,
        categories=CATEGORIES,
    )


@admin_bp.route("/connections/new", methods=["GET", "POST"])
@roles_required("admin")
def connection_create():
    consumers_list = query_all(
        "SELECT con.id, con.consumer_code, con.service_area, con.address, u.full_name FROM consumers con JOIN users u ON u.id = con.user_id ORDER BY u.full_name"
    )
    tariffs_list = query_all("SELECT * FROM tariffs WHERE is_active = 1 ORDER BY name")
    if request.method == "POST":
        consumer_id = request.form.get("consumer_id", type=int)
        tariff_id = request.form.get("tariff_id", type=int)
        connection_type = request.form.get("connection_type", "residential").strip()
        load_kw = request.form.get("sanctioned_load_kw", type=float) or 5.0
        voltage = request.form.get("supply_voltage", "230V Single Phase").strip()
        service_address = request.form.get("service_address", "").strip()
        service_area = request.form.get("service_area", "Central Zone").strip()
        status = request.form.get("status", "active").strip()
        installed_date = request.form.get("installed_date", date.today().isoformat()).strip()

        if not consumer_id or not tariff_id or not service_address or load_kw <= 0:
            flash("Consumer, tariff, service address, and positive load (kW) are required.", "danger")
            return render_template(
                "admin/connection_form.html", connection=None, form_data=request.form,
                consumers=consumers_list, tariffs=tariffs_list, areas=SERVICE_AREAS, categories=CATEGORIES,
            ), 400

        conn_num = f"PG-CONN-{secrets.randbelow(8999) + 1000}"
        while query_one("SELECT 1 FROM connections WHERE connection_number = ?", (conn_num,)):
            conn_num = f"PG-CONN-{secrets.randbelow(89999) + 10000}"

        execute_db(
            """
            INSERT INTO connections (
                connection_number, consumer_id, tariff_id, connection_type,
                sanctioned_load_kw, supply_voltage, service_address, service_area,
                status, installed_date
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (conn_num, consumer_id, tariff_id, connection_type, load_kw, voltage, service_address, service_area, status, installed_date),
        )
        flash(f"Connection {conn_num} created successfully.", "success")
        return redirect(url_for("admin.connections"))

    return render_template(
        "admin/connection_form.html", connection=None, form_data={},
        consumers=consumers_list, tariffs=tariffs_list, areas=SERVICE_AREAS, categories=CATEGORIES,
    )


@admin_bp.route("/connections/<int:connection_id>/edit", methods=["GET", "POST"])
@roles_required("admin")
def connection_edit(connection_id: int):
    conn = query_one("SELECT * FROM connections WHERE id = ?", (connection_id,))
    if not conn:
        flash("Connection not found.", "warning")
        return redirect(url_for("admin.connections"))
    consumers_list = query_all(
        "SELECT con.id, con.consumer_code, con.service_area, con.address, u.full_name FROM consumers con JOIN users u ON u.id = con.user_id ORDER BY u.full_name"
    )
    tariffs_list = query_all("SELECT * FROM tariffs ORDER BY name")
    if request.method == "POST":
        tariff_id = request.form.get("tariff_id", type=int)
        connection_type = request.form.get("connection_type", conn["connection_type"]).strip()
        load_kw = request.form.get("sanctioned_load_kw", type=float) or conn["sanctioned_load_kw"]
        voltage = request.form.get("supply_voltage", conn["supply_voltage"]).strip()
        service_address = request.form.get("service_address", conn["service_address"]).strip()
        service_area = request.form.get("service_area", conn["service_area"]).strip()
        status = request.form.get("status", conn["status"]).strip()
        installed_date = request.form.get("installed_date", conn["installed_date"]).strip()

        if not tariff_id or not service_address or load_kw <= 0:
            flash("Tariff, address, and positive load are required.", "danger")
            return render_template(
                "admin/connection_form.html", connection=conn, form_data=request.form,
                consumers=consumers_list, tariffs=tariffs_list, areas=SERVICE_AREAS, categories=CATEGORIES,
            ), 400

        execute_db(
            """
            UPDATE connections
            SET tariff_id = ?, connection_type = ?, sanctioned_load_kw = ?, supply_voltage = ?,
                service_address = ?, service_area = ?, status = ?, installed_date = ?, updated_at = datetime('now')
            WHERE id = ?
            """,
            (tariff_id, connection_type, load_kw, voltage, service_address, service_area, status, installed_date, connection_id),
        )
        flash(f"Connection {conn['connection_number']} updated.", "success")
        return redirect(url_for("admin.connections"))

    return render_template(
        "admin/connection_form.html", connection=conn, form_data=dict(conn),
        consumers=consumers_list, tariffs=tariffs_list, areas=SERVICE_AREAS, categories=CATEGORIES,
    )


@admin_bp.route("/meters")
@roles_required("admin")
def meters():
    search = request.args.get("q", "").strip()
    status = request.args.get("status", "").strip()
    clauses = ["1=1"]
    params = []
    if search:
        like = f"%{search}%"
        clauses.append("(m.meter_number LIKE ? OR c.connection_number LIKE ? OR u.full_name LIKE ?)")
        params.extend([like, like, like])
    if status in ("active", "faulty", "damaged", "replaced", "inactive"):
        clauses.append("m.status = ?")
        params.append(status)

    where_sql = " AND ".join(clauses)
    meters_list = query_all(
        f"""
        SELECT m.*, c.connection_number, c.service_area, con.consumer_code, u.full_name AS consumer_name
        FROM meters m
        JOIN connections c ON c.id = m.connection_id
        JOIN consumers con ON con.id = c.consumer_id
        JOIN users u ON u.id = con.user_id
        WHERE {where_sql}
        ORDER BY m.created_at DESC
        """,
        tuple(params),
    )
    return render_template("admin/meters.html", meters=meters_list, search=search, status=status)


@admin_bp.route("/meters/new", methods=["GET", "POST"])
@roles_required("admin")
def meter_create():
    unmetered = query_all(
        """
        SELECT c.id, c.connection_number, con.consumer_code, u.full_name AS consumer_name
        FROM connections c
        JOIN consumers con ON con.id = c.consumer_id
        JOIN users u ON u.id = con.user_id
        LEFT JOIN meters m ON m.connection_id = c.id
        WHERE m.id IS NULL
        ORDER BY c.connection_number
        """
    )
    if request.method == "POST":
        connection_id = request.form.get("connection_id", type=int)
        meter_number = request.form.get("meter_number", "").strip().upper()
        meter_type = request.form.get("meter_type", "smart").strip()
        manufacturer = request.form.get("manufacturer", "PowerGrid Metering").strip()
        installation_date = request.form.get("installation_date", date.today().isoformat()).strip()
        initial_reading = request.form.get("initial_reading", type=float) or 0.0
        status = request.form.get("status", "active").strip()

        if not connection_id or not meter_number or initial_reading < 0:
            flash("Connection, meter number, and non-negative initial reading are required.", "danger")
            return render_template("admin/meter_form.html", meter=None, form_data=request.form, connections=unmetered), 400
        if query_one("SELECT id FROM meters WHERE meter_number = ? OR connection_id = ?", (meter_number, connection_id)):
            flash("Meter number already exists or that connection already has a meter.", "danger")
            return render_template("admin/meter_form.html", meter=None, form_data=request.form, connections=unmetered), 400

        execute_db(
            """
            INSERT INTO meters (
                meter_number, connection_id, meter_type, manufacturer, installation_date,
                initial_reading, current_reading, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (meter_number, connection_id, meter_type, manufacturer, installation_date, initial_reading, initial_reading, status),
        )
        flash(f"Meter {meter_number} registered.", "success")
        return redirect(url_for("admin.meters"))

    return render_template("admin/meter_form.html", meter=None, form_data={}, connections=unmetered)


@admin_bp.route("/meters/<int:meter_id>/edit", methods=["GET", "POST"])
@roles_required("admin")
def meter_edit(meter_id: int):
    meter = query_one(
        """
        SELECT m.*, c.connection_number, u.full_name AS consumer_name
        FROM meters m
        JOIN connections c ON c.id = m.connection_id
        JOIN consumers con ON con.id = c.consumer_id
        JOIN users u ON u.id = con.user_id
        WHERE m.id = ?
        """,
        (meter_id,),
    )
    if not meter:
        flash("Meter not found.", "warning")
        return redirect(url_for("admin.meters"))
    if request.method == "POST":
        meter_type = request.form.get("meter_type", meter["meter_type"]).strip()
        manufacturer = request.form.get("manufacturer", meter["manufacturer"]).strip()
        last_cal = request.form.get("last_calibration_date", "").strip() or None
        status = request.form.get("status", meter["status"]).strip()
        fault_notes = request.form.get("fault_notes", "").strip()
        execute_db(
            """
            UPDATE meters
            SET meter_type = ?, manufacturer = ?, last_calibration_date = ?, status = ?,
                fault_notes = ?, updated_at = datetime('now')
            WHERE id = ?
            """,
            (meter_type, manufacturer, last_cal, status, fault_notes, meter_id),
        )
        flash(f"Meter {meter['meter_number']} updated.", "success")
        return redirect(url_for("admin.meters"))
    return render_template("admin/meter_form.html", meter=meter, form_data=dict(meter), connections=[])


@admin_bp.route("/tariffs")
@roles_required("admin")
def tariffs():
    rows = query_all("SELECT * FROM tariffs ORDER BY connection_type, name")
    parsed_tariffs = []
    for r in rows:
        item = dict(r)
        try:
            item["slabs"] = json.loads(r["slabs_json"])
        except json.JSONDecodeError:
            item["slabs"] = []
        parsed_tariffs.append(item)
    return render_template("admin/tariffs.html", tariffs=parsed_tariffs)


@admin_bp.route("/tariffs/new", methods=["GET", "POST"])
@admin_bp.route("/tariffs/<int:tariff_id>/edit", methods=["GET", "POST"])
@roles_required("admin")
def tariff_form(tariff_id: int | None = None):
    tariff = query_one("SELECT * FROM tariffs WHERE id = ?", (tariff_id,)) if tariff_id else None
    if tariff_id and not tariff:
        flash("Tariff plan not found.", "warning")
        return redirect(url_for("admin.tariffs"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        connection_type = request.form.get("connection_type", "residential").strip()
        slabs_json = request.form.get("slabs_json", "").strip()
        fixed_charge = request.form.get("fixed_charge", type=float) or 0.0
        add_label = request.form.get("additional_charge_label", "Service & Fuel Adjustment").strip()
        add_amount = request.form.get("additional_charge_amount", type=float) or 0.0
        tax_percent = request.form.get("tax_percent", type=float) or 0.0
        lf_percent = request.form.get("late_fee_percent", type=float) or 0.0
        lf_fixed = request.form.get("late_fee_fixed", type=float) or 0.0
        grace_days = request.form.get("grace_days", type=int) or 0
        effective_from = request.form.get("effective_from", date.today().isoformat()).strip()
        is_active = 1 if request.form.get("is_active") == "1" else 0
        description = request.form.get("description", "").strip()

        try:
            if not name:
                raise BillingError("Tariff name is required.")
            cleaned_slabs = parse_slabs(slabs_json)
            if fixed_charge < 0 or add_amount < 0 or tax_percent < 0 or lf_percent < 0 or lf_fixed < 0 or grace_days < 0:
                raise BillingError("Tariff charges, percentages, and grace days cannot be negative.")
        except BillingError as exc:
            flash(str(exc), "danger")
            return render_template("admin/tariff_form.html", tariff=tariff, form_data=request.form, categories=CATEGORIES), 400

        if tariff:
            execute_db(
                """
                UPDATE tariffs
                SET name = ?, connection_type = ?, slabs_json = ?, fixed_charge = ?,
                    additional_charge_label = ?, additional_charge_amount = ?,
                    tax_percent = ?, late_fee_percent = ?, late_fee_fixed = ?,
                    grace_days = ?, effective_from = ?, is_active = ?, description = ?,
                    updated_at = datetime('now')
                WHERE id = ?
                """,
                (name, connection_type, json.dumps(cleaned_slabs), fixed_charge,
                 add_label, add_amount, tax_percent, lf_percent, lf_fixed,
                 grace_days, effective_from, is_active, description, tariff["id"]),
            )
            flash(f"Tariff '{name}' updated successfully.", "success")
        else:
            if query_one("SELECT id FROM tariffs WHERE name = ?", (name,)):
                flash("A tariff with that name already exists.", "danger")
                return render_template("admin/tariff_form.html", tariff=None, form_data=request.form, categories=CATEGORIES), 400
            execute_db(
                """
                INSERT INTO tariffs (
                    name, connection_type, slabs_json, fixed_charge,
                    additional_charge_label, additional_charge_amount,
                    tax_percent, late_fee_percent, late_fee_fixed, grace_days,
                    effective_from, is_active, description
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (name, connection_type, json.dumps(cleaned_slabs), fixed_charge,
                 add_label, add_amount, tax_percent, lf_percent, lf_fixed,
                 grace_days, effective_from, is_active, description),
            )
            flash(f"Tariff '{name}' created successfully.", "success")
        return redirect(url_for("admin.tariffs"))

    default_slabs = json.dumps(
        [
            {"min_units": 0, "max_units": 100, "rate": 3.5},
            {"min_units": 101, "max_units": 300, "rate": 5.5},
            {"min_units": 301, "max_units": None, "rate": 7.5},
        ],
        indent=2,
    )
    form_data = dict(tariff) if tariff else {"slabs_json": default_slabs, "is_active": 1, "grace_days": 5, "tax_percent": 5.0}
    if tariff:
        form_data["slabs_json"] = json.dumps(json.loads(tariff["slabs_json"]), indent=2)
    return render_template("admin/tariff_form.html", tariff=tariff, form_data=form_data, categories=CATEGORIES)


@admin_bp.route("/readings")
@roles_required("admin")
def readings():
    period = request.args.get("period", "").strip()
    status = request.args.get("status", "").strip()
    page = request.args.get("page", 1, type=int)

    clauses = ["1=1"]
    params = []
    if period:
        clauses.append("mr.billing_period = ?")
        params.append(period)
    if status in ("pending", "verified", "rejected"):
        clauses.append("mr.status = ?")
        params.append(status)

    where_sql = " AND ".join(clauses)
    pagination = paginate_query(
        select_sql=f"""
            SELECT mr.*, m.meter_number, c.connection_number, con.consumer_code,
                   u.full_name AS consumer_name, ru.full_name AS recorded_by_name,
                   vu.full_name AS verified_by_name
            FROM meter_readings mr
            JOIN meters m ON m.id = mr.meter_id
            JOIN connections c ON c.id = mr.connection_id
            JOIN consumers con ON con.id = c.consumer_id
            JOIN users u ON u.id = con.user_id
            LEFT JOIN users ru ON ru.id = mr.recorded_by
            LEFT JOIN users vu ON vu.id = mr.verified_by
            WHERE {where_sql}
            ORDER BY mr.billing_period DESC, mr.created_at DESC
        """,
        count_sql=f"SELECT COUNT(*) FROM meter_readings mr WHERE {where_sql}",
        params=tuple(params),
        page=page,
    )
    periods = query_all("SELECT DISTINCT billing_period FROM meter_readings ORDER BY billing_period DESC")
    consumption_chart = chart_monthly_consumption()
    return render_template(
        "admin/readings.html",
        pagination=pagination,
        period=period,
        status=status,
        periods=[p["billing_period"] for p in periods],
        consumption_chart=consumption_chart,
    )


# ─── Billing & Payments Monitoring ────────────────────────────────────────────

@admin_bp.route("/bills")
@roles_required("admin")
def bills():
    refresh_overdue_bills()
    search = request.args.get("q", "").strip()
    period = request.args.get("period", "").strip()
    status = request.args.get("status", "").strip()
    page = request.args.get("page", 1, type=int)

    clauses = ["1=1"]
    params = []
    if search:
        like = f"%{search}%"
        clauses.append("(b.bill_number LIKE ? OR u.full_name LIKE ? OR con.consumer_code LIKE ? OR c.connection_number LIKE ?)")
        params.extend([like, like, like, like])
    if period:
        clauses.append("b.billing_period = ?")
        params.append(period)
    if status in ("pending", "paid", "overdue", "partial", "cancelled"):
        clauses.append("b.status = ?")
        params.append(status)

    where_sql = " AND ".join(clauses)
    pagination = paginate_query(
        select_sql=f"""
            SELECT b.*, con.consumer_code, u.full_name AS consumer_name, c.connection_number, t.name AS tariff_name
            FROM bills b
            JOIN consumers con ON con.id = b.consumer_id
            JOIN users u ON u.id = con.user_id
            JOIN connections c ON c.id = b.connection_id
            JOIN tariffs t ON t.id = b.tariff_id
            WHERE {where_sql}
            ORDER BY b.billing_period DESC, b.created_at DESC
        """,
        count_sql=f"""
            SELECT COUNT(*) FROM bills b
            JOIN consumers con ON con.id = b.consumer_id
            JOIN users u ON u.id = con.user_id
            JOIN connections c ON c.id = b.connection_id
            WHERE {where_sql}
        """,
        params=tuple(params),
        page=page,
    )
    periods = query_all("SELECT DISTINCT billing_period FROM bills ORDER BY billing_period DESC")
    summary = query_one(
        """
        SELECT COALESCE(SUM(total_amount), 0) AS total_billed,
               COALESCE(SUM(amount_paid), 0) AS total_collected,
               SUM(CASE WHEN status = 'paid' THEN 1 ELSE 0 END) AS paid_count,
               SUM(CASE WHEN status = 'overdue' THEN 1 ELSE 0 END) AS overdue_count
        FROM bills WHERE status != 'cancelled'
        """
    )
    return render_template(
        "admin/bills.html",
        pagination=pagination,
        search=search,
        period=period,
        status=status,
        periods=[p["billing_period"] for p in periods],
        summary=summary,
    )


@admin_bp.route("/bills/<int:bill_id>")
@roles_required("admin")
def bill_detail(bill_id: int):
    bill = get_bill_with_details(bill_id)
    if not bill:
        flash("Bill not found.", "warning")
        return redirect(url_for("admin.bills"))
    payments = query_all("SELECT * FROM payments WHERE bill_id = ? ORDER BY payment_date DESC", (bill_id,))
    breakdown = json.loads(bill["breakdown_json"])
    return render_template("admin/bill_detail.html", bill=bill, breakdown=breakdown, payments=payments)


@admin_bp.route("/payments")
@roles_required("admin")
def payments():
    status = request.args.get("status", "").strip()
    search = request.args.get("q", "").strip()
    page = request.args.get("page", 1, type=int)

    clauses = ["1=1"]
    params = []
    if status in ("Pending", "Paid", "Failed"):
        clauses.append("p.status = ?")
        params.append(status)
    if search:
        like = f"%{search}%"
        clauses.append("(p.receipt_number LIKE ? OR p.transaction_ref LIKE ? OR b.bill_number LIKE ? OR u.full_name LIKE ?)")
        params.extend([like, like, like, like])

    where_sql = " AND ".join(clauses)
    pagination = paginate_query(
        select_sql=f"""
            SELECT p.*, b.bill_number, b.billing_period, con.consumer_code, u.full_name AS consumer_name,
                   vu.full_name AS verified_by_name
            FROM payments p
            JOIN bills b ON b.id = p.bill_id
            JOIN consumers con ON con.id = p.consumer_id
            JOIN users u ON u.id = con.user_id
            LEFT JOIN users vu ON vu.id = p.verified_by
            WHERE {where_sql}
            ORDER BY p.payment_date DESC
        """,
        count_sql=f"""
            SELECT COUNT(*) FROM payments p
            JOIN bills b ON b.id = p.bill_id
            JOIN consumers con ON con.id = p.consumer_id
            JOIN users u ON u.id = con.user_id
            WHERE {where_sql}
        """,
        params=tuple(params),
        page=page,
    )
    summary = query_one(
        """
        SELECT COALESCE(SUM(CASE WHEN status = 'Paid' THEN amount ELSE 0 END), 0) AS paid_total,
               COALESCE(SUM(CASE WHEN status = 'Pending' THEN amount ELSE 0 END), 0) AS pending_total,
               COUNT(CASE WHEN status = 'Paid' THEN 1 END) AS paid_count,
               COUNT(CASE WHEN status = 'Pending' THEN 1 END) AS pending_count,
               COUNT(CASE WHEN status = 'Failed' THEN 1 END) AS failed_count
        FROM payments
        """
    )
    return render_template("admin/payments.html", pagination=pagination, status=status, search=search, summary=summary)


# ─── Complaints & Maintenance ─────────────────────────────────────────────────

@admin_bp.route("/complaints")
@roles_required("admin")
def complaints():
    status = request.args.get("status", "").strip()
    search = request.args.get("q", "").strip()
    page = request.args.get("page", 1, type=int)

    clauses = ["1=1"]
    params = []
    if status in COMPLAINT_STATUSES:
        clauses.append("cmp.status = ?")
        params.append(status)
    if search:
        like = f"%{search}%"
        clauses.append("(cmp.complaint_code LIKE ? OR cmp.subject LIKE ? OR u.full_name LIKE ? OR con.consumer_code LIKE ?)")
        params.extend([like, like, like, like])

    where_sql = " AND ".join(clauses)
    pagination = paginate_query(
        select_sql=f"""
            SELECT cmp.*, con.consumer_code, con.service_area, u.full_name AS consumer_name,
                   tu.full_name AS technician_name, t.employee_code
            FROM complaints cmp
            JOIN consumers con ON con.id = cmp.consumer_id
            JOIN users u ON u.id = con.user_id
            LEFT JOIN technicians t ON t.id = cmp.assigned_technician_id
            LEFT JOIN users tu ON tu.id = t.user_id
            WHERE {where_sql}
            ORDER BY cmp.created_at DESC
        """,
        count_sql=f"""
            SELECT COUNT(*) FROM complaints cmp
            JOIN consumers con ON con.id = cmp.consumer_id
            JOIN users u ON u.id = con.user_id
            WHERE {where_sql}
        """,
        params=tuple(params),
        page=page,
    )
    return render_template(
        "admin/complaints.html",
        pagination=pagination,
        status=status,
        search=search,
        statuses=COMPLAINT_STATUSES,
    )


@admin_bp.route("/complaints/<int:complaint_id>", methods=["GET", "POST"])
@roles_required("admin")
def complaint_detail(complaint_id: int):
    cmp = query_one(
        """
        SELECT cmp.*, con.consumer_code, con.service_area, con.user_id AS consumer_user_id,
               u.full_name AS consumer_name, u.email AS consumer_email, u.phone AS consumer_phone,
               c.connection_number, m.id AS meter_id, m.meter_number,
               tu.full_name AS technician_name
        FROM complaints cmp
        JOIN consumers con ON con.id = cmp.consumer_id
        JOIN users u ON u.id = con.user_id
        LEFT JOIN connections c ON c.id = cmp.connection_id
        LEFT JOIN meters m ON m.connection_id = c.id
        LEFT JOIN technicians t ON t.id = cmp.assigned_technician_id
        LEFT JOIN users tu ON tu.id = t.user_id
        WHERE cmp.id = ?
        """,
        (complaint_id,),
    )
    if not cmp:
        flash("Complaint not found.", "warning")
        return redirect(url_for("admin.complaints"))

    if request.method == "POST":
        tech_id = request.form.get("assigned_technician_id", type=int) or None
        new_status = request.form.get("status", cmp["status"]).strip()
        resolution_notes = request.form.get("resolution_notes", "").strip()
        create_task = request.form.get("create_maintenance") == "1"

        if new_status not in COMPLAINT_STATUSES:
            flash("Invalid complaint status.", "danger")
            return redirect(url_for("admin.complaint_detail", complaint_id=complaint_id))

        resolved_at_sql = "datetime('now')" if new_status in ("Resolved", "Closed") else "resolved_at"
        execute_db(
            f"""
            UPDATE complaints
            SET assigned_technician_id = ?, status = ?, resolution_notes = ?,
                resolved_at = {resolved_at_sql}, updated_at = datetime('now')
            WHERE id = ?
            """,
            (tech_id, new_status, resolution_notes, complaint_id),
        )

        if tech_id and create_task:
            existing_task = query_one("SELECT id FROM maintenance_records WHERE complaint_id = ?", (complaint_id,))
            if not existing_task:
                req_code = f"MNT-{secrets.token_hex(3).upper()}"
                execute_db(
                    """
                    INSERT INTO maintenance_records (
                        request_code, technician_id, consumer_id, connection_id, meter_id, complaint_id,
                        title, description, maintenance_type, priority, status, scheduled_date, created_by
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'complaint_visit', ?, 'Assigned', ?, ?)
                    """,
                    (req_code, tech_id, cmp["consumer_id"], cmp["connection_id"], cmp["meter_id"],
                     complaint_id, cmp["subject"], cmp["description"], cmp["priority"],
                     date.today().isoformat(), get_current_user()["id"]),
                )
            tech_row = query_one("SELECT user_id FROM technicians WHERE id = ?", (tech_id,))
            if tech_row:
                create_notification(
                    tech_row["user_id"],
                    f"Complaint Assigned ({cmp['complaint_code']})",
                    f"You have been assigned complaint: {cmp['subject']}",
                    "complaint",
                    "/technician/tasks",
                )

        create_notification(
            cmp["consumer_user_id"],
            f"Complaint Update ({cmp['complaint_code']})",
            f"Status updated to '{new_status}'. {resolution_notes}",
            "complaint",
            "/consumer/complaints",
        )
        flash("Complaint updated successfully.", "success")
        return redirect(url_for("admin.complaint_detail", complaint_id=complaint_id))

    return render_template(
        "admin/complaint_detail.html",
        complaint=cmp,
        technicians=_active_technicians(),
        statuses=COMPLAINT_STATUSES,
    )


@admin_bp.route("/maintenance")
@roles_required("admin")
def maintenance():
    status = request.args.get("status", "").strip()
    page = request.args.get("page", 1, type=int)

    clauses = ["1=1"]
    params = []
    if status in MAINT_STATUSES:
        clauses.append("m.status = ?")
        params.append(status)

    where_sql = " AND ".join(clauses)
    pagination = paginate_query(
        select_sql=f"""
            SELECT m.*, tu.full_name AS technician_name, t.employee_code,
                   cu.full_name AS consumer_name, con.consumer_code, c.connection_number
            FROM maintenance_records m
            LEFT JOIN technicians t ON t.id = m.technician_id
            LEFT JOIN users tu ON tu.id = t.user_id
            LEFT JOIN consumers con ON con.id = m.consumer_id
            LEFT JOIN users cu ON cu.id = con.user_id
            LEFT JOIN connections c ON c.id = m.connection_id
            WHERE {where_sql}
            ORDER BY m.created_at DESC
        """,
        count_sql=f"SELECT COUNT(*) FROM maintenance_records m WHERE {where_sql}",
        params=tuple(params),
        page=page,
    )
    return render_template("admin/maintenance.html", pagination=pagination, status=status, statuses=MAINT_STATUSES)


@admin_bp.route("/maintenance/new", methods=["GET", "POST"])
@roles_required("admin")
def maintenance_create():
    techs = _active_technicians()
    connections_list = query_all(
        """
        SELECT c.id, c.connection_number, c.consumer_id, con.consumer_code, u.full_name AS consumer_name, m.id AS meter_id
        FROM connections c
        JOIN consumers con ON con.id = c.consumer_id
        JOIN users u ON u.id = con.user_id
        LEFT JOIN meters m ON m.connection_id = c.id
        ORDER BY u.full_name
        """
    )
    if request.method == "POST":
        technician_id = request.form.get("technician_id", type=int) or None
        connection_id = request.form.get("connection_id", type=int) or None
        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        mtype = request.form.get("maintenance_type", "routine_inspection").strip()
        priority = request.form.get("priority", "medium").strip()
        scheduled_date = request.form.get("scheduled_date", date.today().isoformat()).strip()

        if not title:
            flash("Maintenance request title is required.", "danger")
            return render_template("admin/maintenance_form.html", technicians=techs, connections=connections_list), 400

        consumer_id = None
        meter_id = None
        if connection_id:
            crow = query_one(
                "SELECT c.consumer_id, m.id AS meter_id FROM connections c LEFT JOIN meters m ON m.connection_id = c.id WHERE c.id = ?",
                (connection_id,),
            )
            if crow:
                consumer_id = crow["consumer_id"]
                meter_id = crow["meter_id"]

        status = "Assigned" if technician_id else "Pending"
        req_code = f"MNT-{date.today().strftime('%Y%m')}-{secrets.token_hex(2).upper()}"
        execute_db(
            """
            INSERT INTO maintenance_records (
                request_code, technician_id, consumer_id, connection_id, meter_id,
                title, description, maintenance_type, priority, status, scheduled_date, created_by
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (req_code, technician_id, consumer_id, connection_id, meter_id,
             title, description, mtype, priority, status, scheduled_date, get_current_user()["id"]),
        )
        if technician_id:
            trow = query_one("SELECT user_id FROM technicians WHERE id = ?", (technician_id,))
            if trow:
                create_notification(
                    trow["user_id"],
                    f"New Maintenance Task ({req_code})",
                    f"{title} scheduled for {scheduled_date}.",
                    "maintenance",
                    "/technician/tasks",
                )
        flash(f"Maintenance request {req_code} created.", "success")
        return redirect(url_for("admin.maintenance"))

    return render_template("admin/maintenance_form.html", technicians=techs, connections=connections_list)


# ─── Reports ──────────────────────────────────────────────────────────────────

@admin_bp.route("/reports")
@roles_required("admin")
def reports():
    refresh_overdue_bills()
    return render_template(
        "admin/reports.html",
        consumption_report=get_monthly_consumption_report(),
        revenue_report=get_monthly_revenue_report(),
        growth_report=get_consumer_growth_report(),
        tech_report=get_technician_performance_report(),
        complaint_report=get_complaint_status_report(),
        charts={
            "monthly_consumption": chart_monthly_consumption(),
            "monthly_revenue": chart_monthly_revenue(),
            "billing_collections": chart_monthly_billing_collections(),
            "highest_consumption": chart_highest_consumption(limit=10),
            "complaint_statuses": chart_complaint_statuses(),
            "technician_status": chart_technician_assignment_status(),
        },
    )
