"""Technician Dashboard routes with strict task and service-area authorization."""

import csv
import io
from datetime import date
from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for

from database import execute_db, get_db, query_all, query_one
from services.analytics_service import chart_technician_assignment_status
from services.auth_service import (
    get_current_technician,
    get_current_user,
    is_valid_billing_period,
    roles_required,
)
from services.billing_service import BillingError, validate_meter_reading
from services.notification_service import create_notification, notify_admins

technician_bp = Blueprint("technician", __name__, url_prefix="/technician")
MAINT_STATUSES = ["Pending", "Assigned", "In Progress", "Completed", "Rejected"]
TASK_SORT_OPTIONS = {
    "newest": "m.created_at DESC, m.id DESC",
    "oldest": "m.created_at ASC, m.id ASC",
    "priority": (
        "CASE m.priority "
        "WHEN 'critical' THEN 4 "
        "WHEN 'high' THEN 3 "
        "WHEN 'medium' THEN 2 "
        "WHEN 'low' THEN 1 "
        "ELSE 0 END DESC, m.created_at DESC, m.id DESC"
    ),
    "status": (
        "CASE m.status "
        "WHEN 'Pending' THEN 1 "
        "WHEN 'Assigned' THEN 2 "
        "WHEN 'In Progress' THEN 3 "
        "WHEN 'Completed' THEN 4 "
        "WHEN 'Rejected' THEN 5 "
        "ELSE 6 END ASC, m.created_at DESC, m.id DESC"
    ),
}
TASK_PRIORITY_BADGES = {
    "critical": ("danger", "bi-exclamation-octagon-fill"),
    "high": ("warning", "bi-arrow-up-circle-fill"),
    "medium": ("primary", "bi-dash-circle-fill"),
    "low": ("secondary", "bi-arrow-down-circle-fill"),
}


def _task_priority_badge(priority) -> tuple[str, str, str]:
    """Return (badge_variant, icon_class, label) for a work-order priority."""
    raw = str(priority or "").strip()
    key = raw.lower()
    if not key:
        return ("secondary", "bi-question-circle", "Unknown")
    variant, icon = TASK_PRIORITY_BADGES.get(key, ("secondary", "bi-question-circle"))
    return (variant, icon, raw.title())


def _authorized_connection_ids(tech) -> set[int]:
    """Return connection IDs belonging to the technician's assigned areas or tasks."""
    rows = query_all(
        """
        SELECT DISTINCT c.id
        FROM connections c
        LEFT JOIN maintenance_records m ON m.connection_id = c.id AND m.technician_id = ?
        LEFT JOIN complaints cmp ON cmp.connection_id = c.id AND cmp.assigned_technician_id = ?
        LEFT JOIN service_assignments sa ON (
            sa.technician_id = ? AND sa.status = 'active'
            AND (sa.connection_id = c.id OR sa.consumer_id = c.consumer_id OR sa.service_area = c.service_area)
        )
        WHERE m.id IS NOT NULL
           OR cmp.id IS NOT NULL
           OR sa.id IS NOT NULL
           OR c.service_area = ?
        """,
        (tech["id"], tech["id"], tech["id"], tech["service_area"]),
    )
    return {r["id"] for r in rows}


def _require_tech():
    tech = get_current_technician()
    if not tech:
        abort(403, description="No technician profile is linked to this account.")
    return tech


@technician_bp.route("/")
@technician_bp.route("/dashboard")
@roles_required("technician")
def dashboard():
    tech = _require_tech()
    user = get_current_user()
    counts = query_one(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN status IN ('Pending', 'Assigned', 'In Progress') THEN 1 ELSE 0 END) AS pending_tasks,
               SUM(CASE WHEN status = 'Pending' THEN 1 ELSE 0 END) AS pending_only_tasks,
               SUM(CASE WHEN status = 'In Progress' THEN 1 ELSE 0 END) AS in_progress_tasks,
               SUM(CASE WHEN status = 'Completed' THEN 1 ELSE 0 END) AS completed_tasks,
               SUM(CASE WHEN status = 'Rejected' THEN 1 ELSE 0 END) AS rejected_tasks
        FROM maintenance_records
        WHERE technician_id = ?
        """,
        (tech["id"],),
    )
    readings_count = query_one(
        "SELECT COUNT(*) AS c FROM meter_readings WHERE recorded_by = ?",
        (user["id"],),
    )["c"]
    active_tasks = query_all(
        """
        SELECT m.*, con.consumer_code, u.full_name AS consumer_name, c.connection_number,
               c.service_address, c.service_area, mt.meter_number, mt.status AS meter_status
        FROM maintenance_records m
        LEFT JOIN consumers con ON con.id = m.consumer_id
        LEFT JOIN users u ON u.id = con.user_id
        LEFT JOIN connections c ON c.id = m.connection_id
        LEFT JOIN meters mt ON mt.id = m.meter_id
        WHERE m.technician_id = ? AND m.status IN ('Pending', 'Assigned', 'In Progress')
        ORDER BY m.scheduled_date ASC, m.created_at DESC
        LIMIT 8
        """,
        (tech["id"],),
    )
    recent_maintenance = query_all(
        """
        SELECT m.id, m.request_code, m.maintenance_type, m.status, m.updated_at,
               u.full_name AS consumer_name
        FROM maintenance_records m
        LEFT JOIN consumers con ON con.id = m.consumer_id
        LEFT JOIN users u ON u.id = con.user_id
        WHERE m.technician_id = ?
        ORDER BY COALESCE(m.updated_at, m.created_at) DESC, m.id DESC
        LIMIT 5
        """,
        (tech["id"],),
    )
    areas = query_all(
        "SELECT * FROM service_assignments WHERE technician_id = ? ORDER BY created_at DESC",
        (tech["id"],),
    )
    status_chart = chart_technician_assignment_status(technician_id=tech["id"])
    return render_template(
        "technician/dashboard.html",
        tech=tech,
        counts=counts,
        readings_count=readings_count,
        active_tasks=active_tasks,
        recent_maintenance=recent_maintenance,
        areas=areas,
        status_chart=status_chart,
    )


@technician_bp.route("/profile")
@roles_required("technician")
def profile():
    tech = _require_tech()
    assignments = query_all(
        "SELECT * FROM service_assignments WHERE technician_id = ? ORDER BY created_at DESC",
        (tech["id"],),
    )
    return render_template("technician/profile.html", tech=tech, assignments=assignments)


@technician_bp.route("/tasks")
@roles_required("technician")
def tasks():
    tech = _require_tech()
    search = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "").strip()
    if status_filter not in MAINT_STATUSES:
        status_filter = ""
    view_mode = request.args.get("view", "all").strip()
    if view_mode not in ("all", "pending", "completed"):
        view_mode = "all"
    sort = request.args.get("sort", "newest").strip().lower()
    if sort not in TASK_SORT_OPTIONS:
        sort = "newest"
    order_by_sql = TASK_SORT_OPTIONS[sort]

    clauses = ["m.technician_id = ?"]
    params = [tech["id"]]
    if search:
        like = f"%{search.lower()}%"
        clauses.append(
            "("
            "CAST(m.id AS TEXT) = ? "
            "OR LOWER(COALESCE(m.request_code, '')) LIKE ? "
            "OR LOWER(COALESCE(m.title, '')) LIKE ? "
            "OR LOWER(COALESCE(m.description, '')) LIKE ? "
            "OR LOWER(COALESCE(cmp.subject, '')) LIKE ? "
            "OR LOWER(COALESCE(cmp.description, '')) LIKE ? "
            "OR LOWER(COALESCE(u.full_name, '')) LIKE ? "
            "OR LOWER(COALESCE(con.consumer_code, '')) LIKE ? "
            "OR LOWER(COALESCE(c.service_area, con.service_area, '')) LIKE ?"
            ")"
        )
        params.extend([search, like, like, like, like, like, like, like, like])
    if status_filter:
        clauses.append("m.status = ?")
        params.append(status_filter)
        view_mode = "all"
    elif view_mode == "pending":
        clauses.append("m.status IN ('Pending', 'Assigned', 'In Progress')")
    elif view_mode == "completed":
        clauses.append("m.status = 'Completed'")

    where_sql = " AND ".join(clauses)
    rows = query_all(
        f"""
        SELECT m.*, con.consumer_code, u.full_name AS consumer_name, c.connection_number,
               c.service_address, COALESCE(c.service_area, con.service_area) AS service_area,
               mt.meter_number, mt.status AS meter_status
        FROM maintenance_records m
        LEFT JOIN consumers con ON con.id = m.consumer_id
        LEFT JOIN users u ON u.id = con.user_id
        LEFT JOIN connections c ON c.id = m.connection_id
        LEFT JOIN meters mt ON mt.id = m.meter_id
        LEFT JOIN complaints cmp ON cmp.id = m.complaint_id
        WHERE {where_sql}
        ORDER BY {order_by_sql}
        """,
        tuple(params),
    )
    return render_template(
        "technician/tasks.html",
        tasks=rows,
        search=search,
        status_filter=status_filter,
        view_mode=view_mode,
        sort=sort,
        statuses=MAINT_STATUSES,
        task_priority_badge=_task_priority_badge,
    )


@technician_bp.route("/tasks/<int:task_id>", methods=["GET", "POST"])
@roles_required("technician")
def task_detail(task_id: int):
    tech = _require_tech()
    task = query_one(
        """
        SELECT m.*, con.consumer_code, con.user_id AS consumer_user_id,
               u.full_name AS consumer_name, u.phone AS consumer_phone, u.email AS consumer_email,
               c.connection_number, c.service_address, c.service_area,
               mt.meter_number, mt.status AS meter_status, mt.current_reading, mt.fault_notes,
               cmp.complaint_code, cmp.subject AS complaint_subject
        FROM maintenance_records m
        LEFT JOIN consumers con ON con.id = m.consumer_id
        LEFT JOIN users u ON u.id = con.user_id
        LEFT JOIN connections c ON c.id = m.connection_id
        LEFT JOIN meters mt ON mt.id = m.meter_id
        LEFT JOIN complaints cmp ON cmp.id = m.complaint_id
        WHERE m.id = ?
        """,
        (task_id,),
    )
    if not task:
        abort(404, description="Maintenance task not found.")
    if task["technician_id"] != tech["id"]:
        abort(403, description="You are only authorized to view and update your own assigned tasks.")

    if request.method == "POST":
        return_to = request.form.get("return_to", "").strip()
        redirect_url = (
            url_for(
                "technician.tasks",
                q=request.form.get("q", "").strip() or None,
                status=request.form.get("filter_status", "").strip() or None,
                sort=request.form.get("sort", "").strip() or None,
                view=request.form.get("view", "").strip() or None,
            )
            if return_to == "tasks"
            else url_for("technician.task_detail", task_id=task_id)
        )
        new_status = request.form.get("status", task["status"]).strip()
        visit_notes = request.form.get("visit_notes", task["visit_notes"] or "").strip()
        inspection_details = request.form.get("inspection_details", task["inspection_details"] or "").strip()
        meter_condition = request.form.get("meter_condition", task["meter_condition"] or "good").strip()

        if new_status not in MAINT_STATUSES:
            flash("Invalid maintenance status.", "danger")
            return redirect(redirect_url)
        if meter_condition not in ("good", "faulty", "damaged", "replaced"):
            meter_condition = "good"

        completed_date = date.today().isoformat() if new_status == "Completed" else task["completed_date"]
        db = get_db()
        db.execute(
            """
            UPDATE maintenance_records
            SET status = ?, visit_notes = ?, inspection_details = ?, meter_condition = ?,
                completed_date = ?, updated_at = datetime('now')
            WHERE id = ? AND technician_id = ?
            """,
            (new_status, visit_notes, inspection_details, meter_condition, completed_date, task_id, tech["id"]),
        )

        # Reflect meter condition on meter record if explicitly submitted as faulty/damaged/replaced
        if "meter_condition" in request.form and task["meter_id"] and meter_condition in ("faulty", "damaged", "replaced"):
            new_meter_status = "active" if meter_condition == "replaced" else meter_condition
            db.execute(
                "UPDATE meters SET status = ?, fault_notes = ?, updated_at = datetime('now') WHERE id = ?",
                (new_meter_status, visit_notes or inspection_details, task["meter_id"]),
            )

        # Sync parent complaint status when linked
        if task["complaint_id"]:
            comp_map = {
                "In Progress": "In Progress",
                "Completed": "Resolved",
                "Rejected": "Rejected",
                "Assigned": "Assigned",
                "Pending": "Pending",
            }
            comp_status = comp_map.get(new_status, "In Progress")
            resolved_sql = "datetime('now')" if comp_status == "Resolved" else "resolved_at"
            db.execute(
                f"""
                UPDATE complaints
                SET status = ?,
                    resolution_notes = CASE WHEN ? != '' THEN ? ELSE resolution_notes END,
                    resolved_at = {resolved_sql},
                    updated_at = datetime('now')
                WHERE id = ?
                """,
                (comp_status, visit_notes or inspection_details, visit_notes or inspection_details, task["complaint_id"]),
            )
        db.commit()

        if task["consumer_user_id"]:
            create_notification(
                task["consumer_user_id"],
                f"Maintenance Update ({task['request_code']})",
                f"Your service request '{task['title']}' is now {new_status}.",
                "maintenance",
                "/consumer/notifications",
            )
        notify_admins(
            f"Task {task['request_code']} Updated to {new_status}",
            f"Technician updated '{task['title']}'. Meter condition: {meter_condition}.",
            "maintenance",
            "/admin/maintenance",
        )
        flash(f"Task {task['request_code']} updated to {new_status}.", "success")
        return redirect(redirect_url)

    return render_template("technician/task_detail.html", task=task, statuses=MAINT_STATUSES)


@technician_bp.route("/consumers")
@roles_required("technician")
def consumers():
    tech = _require_tech()
    allowed_ids = _authorized_connection_ids(tech)
    if not allowed_ids:
        return render_template("technician/consumers.html", consumers=[], tech=tech)

    placeholders = ",".join("?" for _ in allowed_ids)
    rows = query_all(
        f"""
        SELECT c.id AS connection_id, c.connection_number, c.connection_type, c.service_area,
               c.service_address, c.status AS connection_status,
               con.id AS consumer_id, con.consumer_code,
               u.full_name, u.phone, u.email,
               m.id AS meter_id, m.meter_number, m.current_reading, m.status AS meter_status
        FROM connections c
        JOIN consumers con ON con.id = c.consumer_id
        JOIN users u ON u.id = con.user_id
        LEFT JOIN meters m ON m.connection_id = c.id
        WHERE c.id IN ({placeholders})
        ORDER BY c.service_area, u.full_name
        """,
        tuple(allowed_ids),
    )
    return render_template("technician/consumers.html", consumers=rows, tech=tech)


@technician_bp.route("/readings")
@roles_required("technician")
def readings():
    tech = _require_tech()
    allowed_ids = _authorized_connection_ids(tech)
    if not allowed_ids:
        return render_template("technician/readings.html", readings=[], tech=tech)

    placeholders = ",".join("?" for _ in allowed_ids)
    rows = query_all(
        f"""
        SELECT mr.*, m.meter_number, c.connection_number, con.consumer_code,
               u.full_name AS consumer_name, ru.full_name AS recorded_by_name
        FROM meter_readings mr
        JOIN meters m ON m.id = mr.meter_id
        JOIN connections c ON c.id = mr.connection_id
        JOIN consumers con ON con.id = c.consumer_id
        JOIN users u ON u.id = con.user_id
        LEFT JOIN users ru ON ru.id = mr.recorded_by
        WHERE mr.connection_id IN ({placeholders})
        ORDER BY mr.billing_period DESC, mr.created_at DESC
        LIMIT 100
        """,
        tuple(allowed_ids),
    )
    return render_template("technician/readings.html", readings=rows, tech=tech)


@technician_bp.route("/readings/new", methods=["GET", "POST"])
@roles_required("technician")
def reading_create():
    tech = _require_tech()
    user = get_current_user()
    allowed_ids = _authorized_connection_ids(tech)
    if allowed_ids:
        placeholders = ",".join("?" for _ in allowed_ids)
        connections = query_all(
            f"""
            SELECT c.id, c.connection_number, c.service_area, con.consumer_code,
                   u.full_name AS consumer_name, m.id AS meter_id, m.meter_number,
                   m.current_reading, m.status AS meter_status
            FROM connections c
            JOIN consumers con ON con.id = c.consumer_id
            JOIN users u ON u.id = con.user_id
            JOIN meters m ON m.connection_id = c.id
            WHERE c.id IN ({placeholders})
            ORDER BY u.full_name
            """,
            tuple(allowed_ids),
        )
    else:
        connections = []

    preselect_conn_id = request.args.get("connection_id", type=int)

    if request.method == "POST":
        connection_id = request.form.get("connection_id", type=int)
        billing_period = request.form.get("billing_period", "").strip()
        reading_date = request.form.get("reading_date", date.today().isoformat()).strip()
        current_reading_raw = request.form.get("current_reading", "")
        notes = request.form.get("notes", "").strip()
        is_faulty = 1 if request.form.get("is_faulty") == "1" else 0

        if connection_id not in allowed_ids:
            abort(403, description="You are not authorized to record readings for this connection.")
        if not is_valid_billing_period(billing_period):
            flash("Billing period must use YYYY-MM format.", "danger")
            return render_template(
                "technician/reading_form.html",
                connections=connections,
                preselect_conn_id=connection_id,
                default_period=billing_period or date.today().strftime("%Y-%m"),
                today=date.today().isoformat(),
            ), 400

        meter = query_one(
            """
            SELECT m.*, con.assigned_billing_officer_id, c.connection_number
            FROM meters m
            JOIN connections c ON c.id = m.connection_id
            JOIN consumers con ON con.id = c.consumer_id
            WHERE m.connection_id = ?
            """,
            (connection_id,),
        )
        if not meter:
            flash("No meter is linked to this connection.", "danger")
            return redirect(url_for("technician.readings"))

        dup = query_one(
            """
            SELECT id, status FROM meter_readings
            WHERE connection_id = ? AND billing_period = ? AND status IN ('pending', 'verified')
            """,
            (connection_id, billing_period),
        )
        if dup:
            flash(
                f"A {dup['status']} meter reading already exists for {meter['connection_number']} in {billing_period}.",
                "danger",
            )
            return render_template(
                "technician/reading_form.html",
                connections=connections,
                preselect_conn_id=connection_id,
                default_period=billing_period,
                today=date.today().isoformat(),
            ), 400

        prev_reading = float(meter["current_reading"])
        try:
            units = validate_meter_reading(prev_reading, current_reading_raw)
        except BillingError as exc:
            flash(str(exc), "danger")
            return render_template(
                "technician/reading_form.html",
                connections=connections,
                preselect_conn_id=connection_id,
                default_period=billing_period,
                today=date.today().isoformat(),
            ), 400

        curr_reading = round(float(current_reading_raw), 2)
        db = get_db()
        db.execute(
            """
            INSERT INTO meter_readings (
                meter_id, connection_id, billing_period, reading_date,
                previous_reading, current_reading, consumption_units,
                recorded_by, source, status, notes, is_faulty
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'technician', 'pending', ?, ?)
            """,
            (meter["id"], connection_id, billing_period, reading_date,
             prev_reading, curr_reading, units, user["id"], notes, is_faulty),
        )
        db.execute(
            "UPDATE meters SET current_reading = ?, updated_at = datetime('now') WHERE id = ?",
            (curr_reading, meter["id"]),
        )
        if is_faulty:
            db.execute(
                "UPDATE meters SET status = 'faulty', fault_notes = ?, updated_at = datetime('now') WHERE id = ?",
                (notes or "Marked faulty during meter reading visit.", meter["id"]),
            )
        db.commit()

        if meter["assigned_billing_officer_id"]:
            create_notification(
                meter["assigned_billing_officer_id"],
                f"New Meter Reading ({billing_period})",
                f"Connection {meter['connection_number']} recorded {units:.2f} kWh — ready for verification.",
                "reading",
                "/billing/readings",
            )
        flash(
            f"Meter reading saved ({units:.2f} kWh) and submitted for billing officer verification.",
            "success",
        )
        return redirect(url_for("technician.readings"))

    return render_template(
        "technician/reading_form.html",
        connections=connections,
        preselect_conn_id=preselect_conn_id,
        default_period=date.today().strftime("%Y-%m"),
        today=date.today().isoformat(),
    )


@technician_bp.route("/report-fault", methods=["GET", "POST"])
@roles_required("technician")
def report_fault():
    tech = _require_tech()
    allowed_ids = _authorized_connection_ids(tech)
    if allowed_ids:
        placeholders = ",".join("?" for _ in allowed_ids)
        meters = query_all(
            f"""
            SELECT m.*, c.connection_number, con.consumer_code, u.full_name AS consumer_name
            FROM meters m
            JOIN connections c ON c.id = m.connection_id
            JOIN consumers con ON con.id = c.consumer_id
            JOIN users u ON u.id = con.user_id
            WHERE c.id IN ({placeholders})
            ORDER BY m.meter_number
            """,
            tuple(allowed_ids),
        )
    else:
        meters = []

    if request.method == "POST":
        meter_id = request.form.get("meter_id", type=int)
        condition = request.form.get("condition", "faulty").strip()
        fault_notes = request.form.get("fault_notes", "").strip()

        meter = query_one("SELECT * FROM meters WHERE id = ?", (meter_id,))
        if not meter or meter["connection_id"] not in allowed_ids:
            abort(403, description="You are not authorized to report faults for this meter.")
        if condition not in ("faulty", "damaged"):
            flash("Select either faulty or damaged condition.", "danger")
            return render_template("technician/fault_report.html", meters=meters), 400
        if not fault_notes:
            flash("Please describe the fault or damage observed.", "danger")
            return render_template("technician/fault_report.html", meters=meters), 400

        execute_db(
            "UPDATE meters SET status = ?, fault_notes = ?, updated_at = datetime('now') WHERE id = ?",
            (condition, fault_notes, meter_id),
        )
        notify_admins(
            f"Meter {meter['meter_number']} Reported {condition.title()}",
            f"Technician reported: {fault_notes}",
            "maintenance",
            "/admin/meters",
        )
        flash(f"Meter {meter['meter_number']} flagged as {condition}. Admin notified.", "success")
        return redirect(url_for("technician.report_fault"))

    return render_template("technician/fault_report.html", meters=meters)


@technician_bp.route("/report")
@roles_required("technician")
def report():
    tech = _require_tech()
    user = get_current_user()
    summary = query_one(
        """
        SELECT COUNT(*) AS total_tasks,
               SUM(CASE WHEN status = 'Completed' THEN 1 ELSE 0 END) AS completed,
               SUM(CASE WHEN status IN ('Pending','Assigned','In Progress') THEN 1 ELSE 0 END) AS open_tasks,
               SUM(CASE WHEN status = 'Rejected' THEN 1 ELSE 0 END) AS rejected
        FROM maintenance_records
        WHERE technician_id = ?
        """,
        (tech["id"],),
    )
    history = query_all(
        """
        SELECT m.*, con.consumer_code, u.full_name AS consumer_name, c.connection_number
        FROM maintenance_records m
        LEFT JOIN consumers con ON con.id = m.consumer_id
        LEFT JOIN users u ON u.id = con.user_id
        LEFT JOIN connections c ON c.id = m.connection_id
        WHERE m.technician_id = ?
        ORDER BY m.updated_at DESC
        """,
        (tech["id"],),
    )
    readings_logged = query_all(
        """
        SELECT mr.*, m.meter_number, c.connection_number
        FROM meter_readings mr
        JOIN meters m ON m.id = mr.meter_id
        JOIN connections c ON c.id = mr.connection_id
        WHERE mr.recorded_by = ?
        ORDER BY mr.created_at DESC
        LIMIT 30
        """,
        (user["id"],),
    )
    return render_template(
        "technician/report.html",
        tech=tech,
        summary=summary,
        history=history,
        readings_logged=readings_logged,
    )


@technician_bp.route("/report/export")
@roles_required("technician")
def report_export():
    tech = _require_tech()
    rows = query_all(
        """
        SELECT m.request_code, m.title, m.maintenance_type, m.priority, m.status,
               m.scheduled_date, m.completed_date, m.meter_condition, m.visit_notes,
               c.connection_number, u.full_name AS consumer_name
        FROM maintenance_records m
        LEFT JOIN connections c ON c.id = m.connection_id
        LEFT JOIN consumers con ON con.id = m.consumer_id
        LEFT JOIN users u ON u.id = con.user_id
        WHERE m.technician_id = ?
        ORDER BY m.created_at DESC
        """,
        (tech["id"],),
    )
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Request Code", "Title", "Type", "Priority", "Status", "Scheduled", "Completed", "Meter Condition", "Connection", "Consumer", "Visit Notes"])
    for r in rows:
        writer.writerow([
            r["request_code"], r["title"], r["maintenance_type"], r["priority"], r["status"],
            r["scheduled_date"] or "", r["completed_date"] or "", r["meter_condition"] or "",
            r["connection_number"] or "", r["consumer_name"] or "", r["visit_notes"] or "",
        ])
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=technician_report_{tech['employee_code']}.csv"},
    )
