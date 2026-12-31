"""Consumer Dashboard routes scoped strictly to the authenticated consumer's records."""

import csv
import io
import json
import secrets
from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

from database import execute_db, query_all, query_one
from services.analytics_service import chart_monthly_consumption
from services.auth_service import (
    get_current_consumer,
    get_current_user,
    is_valid_email,
    roles_required,
)
from services.billing_service import (
    BillingError,
    get_bill_with_details,
    record_payment,
    refresh_overdue_bills,
)
from services.notification_service import get_user_notifications, mark_all_read, notify_admins
from services.pdf_service import generate_bill_pdf

consumer_bp = Blueprint("consumer", __name__, url_prefix="/consumer")


CONSUMER_BILL_STATUS_BADGES = {
    "paid": ("success", "bi-check-circle-fill"),
    "pending": ("warning", "bi-hourglass-split"),
    "overdue": ("danger", "bi-exclamation-octagon-fill"),
    "partial": ("info", "bi-pie-chart-fill"),
    "cancelled": ("secondary", "bi-x-circle-fill"),
}


def _consumer_bill_status_badge(status) -> tuple[str, str, str]:
    """Return (badge_variant, icon_class, label) for a consumer bill status."""
    raw = str(status or "").strip()
    key = raw.lower()
    if not key:
        return ("secondary", "bi-question-circle", "Unknown")
    variant, icon = CONSUMER_BILL_STATUS_BADGES.get(key, ("secondary", "bi-question-circle"))
    return (variant, icon, raw.title())


def _require_consumer():
    consumer = get_current_consumer()
    if not consumer:
        abort(403, description="No consumer profile is linked to this account.")
    return consumer


def _calculate_usage_comparison(labels: list, values: list) -> dict:
    """Compare the latest month's electricity consumption against the previous month."""
    current_units = float(values[-1]) if values else 0.0
    current_period = labels[-1] if labels else None
    previous_units = float(values[-2]) if len(values) >= 2 else None
    previous_period = labels[-2] if len(labels) >= 2 else None

    if previous_units is None:
        return {
            "current_units": current_units,
            "current_period": current_period,
            "previous_units": None,
            "previous_period": None,
            "percent_change": None,
            "direction": "none",
            "status_note": "No previous month data",
        }

    if previous_units == 0:
        return {
            "current_units": current_units,
            "current_period": current_period,
            "previous_units": 0.0,
            "previous_period": previous_period,
            "percent_change": None,
            "direction": "none",
            "status_note": "Previous month usage was 0 kWh",
        }

    pct = round(((current_units - previous_units) / previous_units) * 100, 1)
    if pct > 0:
        direction = "up"
    elif pct < 0:
        direction = "down"
    else:
        direction = "flat"

    return {
        "current_units": current_units,
        "current_period": current_period,
        "previous_units": previous_units,
        "previous_period": previous_period,
        "percent_change": pct,
        "direction": direction,
        "status_note": None,
    }


@consumer_bp.route("/")
@consumer_bp.route("/dashboard")
@roles_required("consumer")
def dashboard():
    refresh_overdue_bills()
    consumer = _require_consumer()
    user = get_current_user()

    connections = query_all(
        """
        SELECT c.*, t.name AS tariff_name, m.meter_number, m.meter_type,
               m.current_reading, m.status AS meter_status
        FROM connections c
        JOIN tariffs t ON t.id = c.tariff_id
        LEFT JOIN meters m ON m.connection_id = c.id
        WHERE c.consumer_id = ?
        """,
        (consumer["id"],),
    )
    current_bill = query_one(
        """
        SELECT * FROM bills
        WHERE consumer_id = ? AND status != 'cancelled'
        ORDER BY billing_period DESC, id DESC
        LIMIT 1
        """,
        (consumer["id"],),
    )
    totals = query_one(
        """
        SELECT COUNT(*) AS bill_count,
               COALESCE(SUM(CASE WHEN status IN ('pending','overdue','partial') THEN total_amount - amount_paid ELSE 0 END), 0) AS due_amount,
               COALESCE(SUM(amount_paid), 0) AS total_paid
        FROM bills
        WHERE consumer_id = ? AND status != 'cancelled'
        """,
        (consumer["id"],),
    )
    open_complaints = query_one(
        "SELECT COUNT(*) AS c FROM complaints WHERE consumer_id = ? AND status NOT IN ('Resolved','Closed','Rejected')",
        (consumer["id"],),
    )["c"]
    recent_bills = query_all(
        "SELECT * FROM bills WHERE consumer_id = ? ORDER BY billing_period DESC LIMIT 5",
        (consumer["id"],),
    )
    notifications = get_user_notifications(user["id"], limit=5)
    consumption_chart = chart_monthly_consumption(consumer_id=consumer["id"])
    latest_units = consumption_chart["values"][-1] if consumption_chart["values"] else 0.0
    usage_comparison = _calculate_usage_comparison(
        consumption_chart["labels"], consumption_chart["values"]
    )

    return render_template(
        "consumer/dashboard.html",
        consumer=consumer,
        connections=connections,
        current_bill=current_bill,
        totals=totals,
        open_complaints=open_complaints,
        recent_bills=recent_bills,
        notifications=notifications,
        consumption_chart=consumption_chart,
        latest_units=latest_units,
        usage_comparison=usage_comparison,
    )


@consumer_bp.route("/profile", methods=["GET", "POST"])
@roles_required("consumer")
def profile():
    consumer = _require_consumer()
    user = get_current_user()
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip()
        phone = request.form.get("phone", "").strip()
        address = request.form.get("address", "").strip()
        city = request.form.get("city", "").strip()
        state = request.form.get("state", "").strip()
        postal_code = request.form.get("postal_code", "").strip()

        if not full_name or not address or not is_valid_email(email):
            flash("Valid full name, email, and address are required.", "danger")
            return redirect(url_for("consumer.profile"))

        conflict = query_one("SELECT id FROM users WHERE email = ? AND id != ?", (email, user["id"]))
        if conflict:
            flash("That email address is already in use.", "danger")
            return redirect(url_for("consumer.profile"))

        execute_db(
            "UPDATE users SET full_name = ?, email = ?, phone = ?, updated_at = datetime('now') WHERE id = ?",
            (full_name, email, phone, user["id"]),
        )
        execute_db(
            """
            UPDATE consumers
            SET address = ?, city = ?, state = ?, postal_code = ?, updated_at = datetime('now')
            WHERE id = ?
            """,
            (address, city, state, postal_code, consumer["id"]),
        )
        flash("Your profile has been updated.", "success")
        return redirect(url_for("consumer.profile"))

    return render_template("consumer/profile.html", consumer=consumer, profile_user=user)


@consumer_bp.route("/connection")
@roles_required("consumer")
def connection():
    consumer = _require_consumer()
    connections = query_all(
        """
        SELECT c.*, t.name AS tariff_name, t.slabs_json, t.fixed_charge,
               t.additional_charge_label, t.additional_charge_amount, t.tax_percent,
               t.late_fee_percent, t.late_fee_fixed, t.grace_days,
               m.meter_number, m.meter_type, m.manufacturer, m.installation_date,
               m.last_calibration_date, m.current_reading, m.status AS meter_status, m.fault_notes
        FROM connections c
        JOIN tariffs t ON t.id = c.tariff_id
        LEFT JOIN meters m ON m.connection_id = c.id
        WHERE c.consumer_id = ?
        """,
        (consumer["id"],),
    )
    enriched = []
    for row in connections:
        d = dict(row)
        d["slabs"] = json.loads(row["slabs_json"])
        enriched.append(d)
    return render_template("consumer/connection.html", connections=enriched, consumer=consumer)


def _get_consumer_bills(consumer_id: int) -> tuple[list, str, str]:
    """Fetch bills scoped strictly to consumer_id using active search/status filters."""
    search = request.args.get("q", "").strip()
    status = request.args.get("status", "").strip().lower()
    if status not in ("pending", "paid", "overdue", "partial"):
        status = ""

    clauses = ["b.consumer_id = ?"]
    params = [consumer_id]
    if search:
        like = f"%{search.lower()}%"
        clauses.append(
            "("
            "CAST(b.id AS TEXT) = ? "
            "OR LOWER(b.bill_number) LIKE ? "
            "OR LOWER(b.billing_period) LIKE ? "
            "OR LOWER(b.status) LIKE ?"
            ")"
        )
        params.extend([search, like, like, like])
    if status:
        clauses.append("b.status = ?")
        params.append(status)

    where_sql = " AND ".join(clauses)
    rows = query_all(
        f"""
        SELECT b.*, c.connection_number, t.name AS tariff_name,
               (
                   SELECT MAX(p.payment_date)
                   FROM payments p
                   WHERE p.bill_id = b.id AND p.consumer_id = b.consumer_id AND p.status = 'Paid'
               ) AS payment_date
        FROM bills b
        JOIN connections c ON c.id = b.connection_id
        JOIN tariffs t ON t.id = b.tariff_id
        WHERE {where_sql}
        ORDER BY b.billing_period DESC, b.id DESC
        """,
        tuple(params),
    )
    return rows, search, status


@consumer_bp.route("/bills")
@roles_required("consumer")
def bills():
    refresh_overdue_bills()
    consumer = _require_consumer()
    rows, search, status = _get_consumer_bills(consumer["id"])
    return render_template(
        "consumer/bills.html",
        bills=rows,
        search=search,
        status=status,
        bill_status_badge=_consumer_bill_status_badge,
    )


@consumer_bp.route("/bills/export-csv")
@roles_required("consumer")
def export_bills_csv():
    refresh_overdue_bills()
    consumer = _require_consumer()
    rows, _, status = _get_consumer_bills(consumer["id"])

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Bill ID",
        "Bill Number",
        "Billing Period",
        "Units Consumed",
        "Total Amount",
        "Payment Status",
        "Due Date",
        "Payment Date",
    ])
    for r in rows:
        writer.writerow([
            r["id"],
            r["bill_number"],
            r["billing_period"],
            f"{float(r['units_consumed'] or 0):.2f}",
            f"{float(r['total_amount'] or 0):.2f}",
            str(r["status"] or "").title(),
            r["due_date"],
            r["payment_date"][:16] if r["payment_date"] else "",
        ])

    filename = f"powergrid_bills_{consumer['consumer_code'].lower()}_{status or 'all'}.csv"
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@consumer_bp.route("/bills/<int:bill_id>")
@roles_required("consumer")
def bill_detail(bill_id: int):
    consumer = _require_consumer()
    bill = get_bill_with_details(bill_id)
    if not bill:
        abort(404, description="Bill not found.")
    if bill["consumer_id"] != consumer["id"]:
        abort(403, description="You are only allowed to view your own electricity bills.")

    breakdown = json.loads(bill["breakdown_json"])
    payments = query_all(
        "SELECT * FROM payments WHERE bill_id = ? AND consumer_id = ? ORDER BY payment_date DESC",
        (bill_id, consumer["id"]),
    )
    prev_bill = query_one(
        """
        SELECT id, bill_number, billing_period
        FROM bills
        WHERE consumer_id = ?
          AND (billing_period < ? OR (billing_period = ? AND id < ?))
        ORDER BY billing_period DESC, id DESC
        LIMIT 1
        """,
        (consumer["id"], bill["billing_period"], bill["billing_period"], bill["id"]),
    )
    next_bill = query_one(
        """
        SELECT id, bill_number, billing_period
        FROM bills
        WHERE consumer_id = ?
          AND (billing_period > ? OR (billing_period = ? AND id > ?))
        ORDER BY billing_period ASC, id ASC
        LIMIT 1
        """,
        (consumer["id"], bill["billing_period"], bill["billing_period"], bill["id"]),
    )
    return render_template(
        "consumer/bill_detail.html",
        bill=bill,
        breakdown=breakdown,
        payments=payments,
        prev_bill=prev_bill,
        next_bill=next_bill,
    )


@consumer_bp.route("/bills/<int:bill_id>/pdf")
@roles_required("consumer")
def bill_pdf(bill_id: int):
    consumer = _require_consumer()
    bill = get_bill_with_details(bill_id)
    if not bill:
        abort(404, description="Bill not found.")
    if bill["consumer_id"] != consumer["id"]:
        abort(403, description="You are only allowed to download your own electricity bills.")
    payments = query_all(
        "SELECT * FROM payments WHERE bill_id = ? AND consumer_id = ? ORDER BY payment_date DESC",
        (bill_id, consumer["id"]),
    )
    pdf_buf = generate_bill_pdf(bill, payments, current_app.config["CURRENCY_PDF_PREFIX"])
    return send_file(
        pdf_buf,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"{bill['bill_number']}.pdf",
    )


@consumer_bp.route("/bills/<int:bill_id>/pay", methods=["GET", "POST"])
@roles_required("consumer")
def pay_bill(bill_id: int):
    refresh_overdue_bills()
    consumer = _require_consumer()
    user = get_current_user()
    bill = get_bill_with_details(bill_id)
    if not bill:
        abort(404, description="Bill not found.")
    if bill["consumer_id"] != consumer["id"]:
        abort(403, description="You are not authorized to pay another consumer's bill.")

    balance = round(max(0.0, float(bill["total_amount"]) - float(bill["amount_paid"])), 2)
    if balance <= 0:
        flash("This bill is already paid in full.", "info")
        return redirect(url_for("consumer.bill_detail", bill_id=bill_id))

    if request.method == "POST":
        method = request.form.get("payment_method", "simulated_upi").strip()
        amount = request.form.get("amount", type=float)
        outcome = request.form.get("simulate_outcome", "Paid").strip()
        if method not in ("simulated_upi", "simulated_card", "simulated_netbanking"):
            flash("Please choose a valid simulated payment method.", "danger")
            return render_template("consumer/pay_bill.html", bill=bill, balance=balance), 400
        if outcome not in ("Paid", "Failed"):
            outcome = "Paid"

        try:
            result = record_payment(
                bill_id=bill_id,
                consumer_id=consumer["id"],
                amount=amount if amount is not None else balance,
                payment_method=method,
                status=outcome,
                is_offline=False,
                recorded_by=user["id"],
                verified_by=None,
                notes=f"Simulated online payment ({outcome}) via {method.replace('_', ' ')}.",
            )
        except BillingError as exc:
            flash(str(exc), "danger")
            return render_template("consumer/pay_bill.html", bill=bill, balance=balance), 400

        if outcome == "Paid":
            flash(
                f"Simulated payment successful! Receipt: {result['receipt_number']} (Ref: {result['transaction_ref']}).",
                "success",
            )
            return redirect(url_for("consumer.bill_detail", bill_id=bill_id))
        flash(
            f"Simulated payment marked as Failed (Ref: {result['transaction_ref']}). You may retry.",
            "warning",
        )
        return redirect(url_for("consumer.pay_bill", bill_id=bill_id))

    return render_template("consumer/pay_bill.html", bill=bill, balance=balance)


@consumer_bp.route("/payments")
@roles_required("consumer")
def payments():
    consumer = _require_consumer()
    rows = query_all(
        """
        SELECT p.*, b.bill_number, b.billing_period
        FROM payments p
        JOIN bills b ON b.id = p.bill_id
        WHERE p.consumer_id = ?
        ORDER BY p.payment_date DESC
        """,
        (consumer["id"],),
    )
    return render_template("consumer/payments.html", payments=rows)


@consumer_bp.route("/readings")
@roles_required("consumer")
def readings():
    consumer = _require_consumer()
    rows = query_all(
        """
        SELECT mr.*, m.meter_number, c.connection_number
        FROM meter_readings mr
        JOIN meters m ON m.id = mr.meter_id
        JOIN connections c ON c.id = mr.connection_id
        WHERE c.consumer_id = ?
        ORDER BY mr.billing_period DESC, mr.created_at DESC
        """,
        (consumer["id"],),
    )
    return render_template("consumer/readings.html", readings=rows)


CONSUMPTION_SORT_OPTIONS = {
    "period_desc": "mr.billing_period DESC",
    "period_asc": "mr.billing_period ASC",
    "units_desc": "total_units DESC, mr.billing_period DESC",
    "units_asc": "total_units ASC, mr.billing_period DESC",
}


@consumer_bp.route("/consumption")
@roles_required("consumer")
def consumption():
    consumer = _require_consumer()
    sort = request.args.get("sort", "period_desc").strip().lower()
    if sort not in CONSUMPTION_SORT_OPTIONS:
        sort = "period_desc"
    order_by_sql = CONSUMPTION_SORT_OPTIONS[sort]

    consumption_chart = chart_monthly_consumption(consumer_id=consumer["id"])
    rows = query_all(
        f"""
        SELECT mr.billing_period,
               ROUND(SUM(mr.consumption_units), 2) AS total_units,
               ROUND(AVG(mr.consumption_units), 2) AS avg_units,
               MAX(mr.reading_date) AS last_reading_date
        FROM meter_readings mr
        JOIN connections c ON c.id = mr.connection_id
        WHERE c.consumer_id = ?
        GROUP BY mr.billing_period
        ORDER BY {order_by_sql}
        """,
        (consumer["id"],),
    )
    total_units = sum(float(r["total_units"] or 0) for r in rows)
    avg_monthly = round(total_units / len(rows), 2) if rows else 0.0
    highest_row = max(rows, key=lambda r: float(r["total_units"] or 0)) if rows else None
    lowest_row = min(rows, key=lambda r: float(r["total_units"] or 0)) if rows else None
    highest_monthly = round(float(highest_row["total_units"] or 0), 2) if highest_row else 0.0
    lowest_monthly = round(float(lowest_row["total_units"] or 0), 2) if lowest_row else 0.0
    highest_period = highest_row["billing_period"] if highest_row else None
    lowest_period = lowest_row["billing_period"] if lowest_row else None
    return render_template(
        "consumer/consumption.html",
        consumption_chart=consumption_chart,
        rows=rows,
        sort=sort,
        total_units=round(total_units, 2),
        avg_monthly=avg_monthly,
        highest_monthly=highest_monthly,
        lowest_monthly=lowest_monthly,
        highest_period=highest_period,
        lowest_period=lowest_period,
    )


@consumer_bp.route("/complaints")
@roles_required("consumer")
def complaints():
    consumer = _require_consumer()
    rows = query_all(
        """
        SELECT cmp.*, c.connection_number, tu.full_name AS technician_name
        FROM complaints cmp
        LEFT JOIN connections c ON c.id = cmp.connection_id
        LEFT JOIN technicians t ON t.id = cmp.assigned_technician_id
        LEFT JOIN users tu ON tu.id = t.user_id
        WHERE cmp.consumer_id = ?
        ORDER BY cmp.created_at DESC
        """,
        (consumer["id"],),
    )
    return render_template("consumer/complaints.html", complaints=rows)


@consumer_bp.route("/complaints/new", methods=["GET", "POST"])
@roles_required("consumer")
def complaint_create():
    consumer = _require_consumer()
    connections = query_all("SELECT id, connection_number, service_address FROM connections WHERE consumer_id = ?", (consumer["id"],))
    if request.method == "POST":
        connection_id = request.form.get("connection_id", type=int) or None
        category = request.form.get("category", "billing").strip()
        priority = request.form.get("priority", "medium").strip()
        subject = request.form.get("subject", "").strip()
        description = request.form.get("description", "").strip()

        if connection_id:
            valid_conn = query_one("SELECT id FROM connections WHERE id = ? AND consumer_id = ?", (connection_id, consumer["id"]))
            if not valid_conn:
                abort(403, description="Invalid connection selected.")
        if not subject or not description:
            flash("Subject and detailed description are required.", "danger")
            return render_template("consumer/complaint_form.html", connections=connections), 400
        if category not in ("billing", "meter_fault", "power_outage", "voltage_issue", "connection", "other"):
            category = "other"
        if priority not in ("low", "medium", "high", "critical"):
            priority = "medium"

        code = f"CMP-{secrets.token_hex(3).upper()}"
        execute_db(
            """
            INSERT INTO complaints (
                complaint_code, consumer_id, connection_id, category, priority, subject, description, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'Pending')
            """,
            (code, consumer["id"], connection_id, category, priority, subject, description),
        )
        notify_admins(
            f"New Complaint Submitted ({code})",
            f"{consumer['consumer_code']}: {subject} ({priority} priority).",
            "complaint",
            "/admin/complaints",
        )
        flash(f"Complaint {code} submitted. Our team will review and assign a technician shortly.", "success")
        return redirect(url_for("consumer.complaints"))

    return render_template("consumer/complaint_form.html", connections=connections)


@consumer_bp.route("/notifications")
@roles_required("consumer")
def notifications():
    user = get_current_user()
    rows = get_user_notifications(user["id"], limit=100)
    return render_template("consumer/notifications.html", notifications=rows)


@consumer_bp.route("/notifications/read-all", methods=["POST"])
@roles_required("consumer")
def notifications_read_all():
    user = get_current_user()
    mark_all_read(user["id"])
    flash("All notifications marked as read.", "success")
    return redirect(url_for("consumer.notifications"))
