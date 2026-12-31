"""Billing Officer Dashboard routes strictly scoped to assigned consumer accounts."""

import csv
import io
import json
from datetime import date
from flask import Blueprint, Response, abort, current_app, flash, redirect, render_template, request, send_file, url_for

from database import execute_db, paginate_query, query_all, query_one
from services.analytics_service import (
    chart_highest_consumption,
    chart_monthly_billing_collections,
    chart_monthly_revenue,
    chart_paid_vs_unpaid_bills,
)
from services.auth_service import get_current_user, roles_required
from services.billing_service import (
    BillingError,
    calculate_bill_breakdown,
    generate_bill_from_reading,
    get_bill_with_details,
    record_payment,
    refresh_overdue_bills,
    verify_payment,
)
from services.notification_service import create_notification
from services.pdf_service import generate_bill_pdf

billing_bp = Blueprint("billing", __name__, url_prefix="/billing")


def _assert_assigned_consumer(consumer_id: int, officer_id: int) -> None:
    row = query_one(
        "SELECT id FROM consumers WHERE id = ? AND assigned_billing_officer_id = ?",
        (consumer_id, officer_id),
    )
    if not row:
        abort(403, description="You are only authorized to manage consumer accounts assigned to you.")


@billing_bp.route("/")
@billing_bp.route("/dashboard")
@roles_required("billing_officer")
def dashboard():
    refresh_overdue_bills()
    user = get_current_user()
    oid = user["id"]

    stats = query_one(
        """
        SELECT (SELECT COUNT(*) FROM consumers WHERE assigned_billing_officer_id = ?) AS accounts,
               (SELECT COUNT(*) FROM meter_readings mr
                JOIN connections c ON c.id = mr.connection_id
                JOIN consumers con ON con.id = c.consumer_id
                WHERE con.assigned_billing_officer_id = ? AND mr.status = 'pending') AS pending_readings,
               (SELECT COUNT(*) FROM bills b
                JOIN consumers con ON con.id = b.consumer_id
                WHERE con.assigned_billing_officer_id = ? AND b.status IN ('pending','partial')) AS pending_bills,
               (SELECT COUNT(*) FROM bills b
                JOIN consumers con ON con.id = b.consumer_id
                WHERE con.assigned_billing_officer_id = ? AND b.status = 'overdue') AS overdue_bills,
               (SELECT COALESCE(SUM(p.amount), 0) FROM payments p
                JOIN consumers con ON con.id = p.consumer_id
                WHERE con.assigned_billing_officer_id = ? AND p.status = 'Paid') AS collected_total,
               (SELECT COUNT(*) FROM payments p
                JOIN consumers con ON con.id = p.consumer_id
                WHERE con.assigned_billing_officer_id = ? AND p.status = 'Pending') AS unverified_payments
        """,
        (oid, oid, oid, oid, oid, oid),
    )
    ready_readings = query_all(
        """
        SELECT mr.*, c.connection_number, con.consumer_code, u.full_name AS consumer_name, m.meter_number
        FROM meter_readings mr
        JOIN connections c ON c.id = mr.connection_id
        JOIN consumers con ON con.id = c.consumer_id
        JOIN users u ON u.id = con.user_id
        JOIN meters m ON m.id = mr.meter_id
        LEFT JOIN bills b ON b.connection_id = mr.connection_id AND b.billing_period = mr.billing_period
        WHERE con.assigned_billing_officer_id = ? AND mr.status = 'verified' AND b.id IS NULL
        ORDER BY mr.billing_period DESC
        LIMIT 6
        """,
        (oid,),
    )
    charts = {
        "billing_collections": chart_monthly_billing_collections(officer_id=oid),
        "paid_vs_unpaid": chart_paid_vs_unpaid_bills(officer_id=oid),
        "monthly_revenue": chart_monthly_revenue(officer_id=oid),
    }
    return render_template("billing/dashboard.html", stats=stats, ready_readings=ready_readings, charts=charts)


@billing_bp.route("/accounts")
@roles_required("billing_officer")
def accounts():
    user = get_current_user()
    search = request.args.get("q", "").strip()
    clauses = ["con.assigned_billing_officer_id = ?"]
    params = [user["id"]]
    if search:
        like = f"%{search}%"
        clauses.append("(u.full_name LIKE ? OR con.consumer_code LIKE ? OR u.email LIKE ? OR con.service_area LIKE ?)")
        params.extend([like, like, like, like])
    where_sql = " AND ".join(clauses)
    rows = query_all(
        f"""
        SELECT con.*, u.full_name, u.email, u.phone,
               (SELECT COUNT(*) FROM connections c WHERE c.consumer_id = con.id) AS conn_count,
               (SELECT COALESCE(SUM(b.total_amount - b.amount_paid), 0)
                FROM bills b WHERE b.consumer_id = con.id AND b.status IN ('pending','overdue','partial')) AS outstanding
        FROM consumers con
        JOIN users u ON u.id = con.user_id
        WHERE {where_sql}
        ORDER BY u.full_name
        """,
        tuple(params),
    )
    return render_template("billing/accounts.html", accounts=rows, search=search)


@billing_bp.route("/readings")
@roles_required("billing_officer")
def readings():
    user = get_current_user()
    status = request.args.get("status", "").strip()
    search = request.args.get("q", "").strip()
    clauses = ["con.assigned_billing_officer_id = ?"]
    params = [user["id"]]
    if status in ("pending", "verified", "rejected"):
        clauses.append("mr.status = ?")
        params.append(status)
    if search:
        like = f"%{search}%"
        clauses.append("(u.full_name LIKE ? OR con.consumer_code LIKE ? OR c.connection_number LIKE ? OR m.meter_number LIKE ?)")
        params.extend([like, like, like, like])

    where_sql = " AND ".join(clauses)
    rows = query_all(
        f"""
        SELECT mr.*, c.connection_number, m.meter_number, con.consumer_code,
               u.full_name AS consumer_name, ru.full_name AS recorded_by_name,
               b.id AS bill_id, b.bill_number
        FROM meter_readings mr
        JOIN connections c ON c.id = mr.connection_id
        JOIN meters m ON m.id = mr.meter_id
        JOIN consumers con ON con.id = c.consumer_id
        JOIN users u ON u.id = con.user_id
        LEFT JOIN users ru ON ru.id = mr.recorded_by
        LEFT JOIN bills b ON b.connection_id = mr.connection_id AND b.billing_period = mr.billing_period
        WHERE {where_sql}
        ORDER BY CASE WHEN mr.status = 'pending' THEN 0 ELSE 1 END, mr.billing_period DESC, mr.created_at DESC
        """,
        tuple(params),
    )
    return render_template("billing/readings.html", readings=rows, status=status, search=search)


@billing_bp.route("/readings/<int:reading_id>/verify", methods=["POST"])
@roles_required("billing_officer")
def verify_reading(reading_id: int):
    user = get_current_user()
    reading = query_one(
        """
        SELECT mr.*, c.consumer_id, c.connection_number, con.assigned_billing_officer_id, con.user_id AS consumer_user_id
        FROM meter_readings mr
        JOIN connections c ON c.id = mr.connection_id
        JOIN consumers con ON con.id = c.consumer_id
        WHERE mr.id = ?
        """,
        (reading_id,),
    )
    if not reading:
        abort(404, description="Meter reading not found.")
    if reading["assigned_billing_officer_id"] != user["id"]:
        abort(403, description="You are not authorized to verify readings for this consumer.")

    action = request.form.get("action", "verify").strip()
    if action not in ("verify", "reject"):
        flash("Invalid action.", "danger")
        return redirect(url_for("billing.readings"))

    if action == "verify":
        dup = query_one(
            """
            SELECT id FROM meter_readings
            WHERE connection_id = ? AND billing_period = ? AND status = 'verified' AND id != ?
            """,
            (reading["connection_id"], reading["billing_period"], reading_id),
        )
        if dup:
            flash("Another verified reading already exists for this connection and billing period.", "danger")
            return redirect(url_for("billing.readings"))
        if float(reading["current_reading"]) < float(reading["previous_reading"]):
            flash("Cannot verify a reading where current reading is lower than previous reading.", "danger")
            return redirect(url_for("billing.readings"))

        execute_db(
            """
            UPDATE meter_readings
            SET status = 'verified', verified_by = ?, verified_at = datetime('now')
            WHERE id = ?
            """,
            (user["id"], reading_id),
        )
        flash(f"Reading for {reading['connection_number']} ({reading['billing_period']}) verified. Ready for billing.", "success")
    else:
        execute_db(
            "UPDATE meter_readings SET status = 'rejected', verified_by = ?, verified_at = datetime('now') WHERE id = ?",
            (user["id"], reading_id),
        )
        flash(f"Reading for {reading['connection_number']} ({reading['billing_period']}) rejected.", "warning")

    return redirect(url_for("billing.readings"))


@billing_bp.route("/generate-bill", methods=["GET", "POST"])
@roles_required("billing_officer")
def generate_bill():
    user = get_current_user()
    eligible = query_all(
        """
        SELECT mr.*, c.connection_number, c.connection_type, m.meter_number,
               con.consumer_code, u.full_name AS consumer_name, t.name AS tariff_name
        FROM meter_readings mr
        JOIN connections c ON c.id = mr.connection_id
        JOIN meters m ON m.id = mr.meter_id
        JOIN consumers con ON con.id = c.consumer_id
        JOIN users u ON u.id = con.user_id
        JOIN tariffs t ON t.id = c.tariff_id
        LEFT JOIN bills b ON b.connection_id = mr.connection_id AND b.billing_period = mr.billing_period
        WHERE con.assigned_billing_officer_id = ? AND mr.status = 'verified' AND b.id IS NULL
        ORDER BY mr.billing_period DESC, u.full_name
        """,
        (user["id"],),
    )

    preview = None
    selected_id = request.args.get("reading_id", type=int) or request.form.get("meter_reading_id", type=int)
    if selected_id:
        rrow = query_one(
            """
            SELECT mr.*, c.tariff_id, con.assigned_billing_officer_id
            FROM meter_readings mr
            JOIN connections c ON c.id = mr.connection_id
            JOIN consumers con ON con.id = c.consumer_id
            WHERE mr.id = ?
            """,
            (selected_id,),
        )
        if rrow and rrow["assigned_billing_officer_id"] == user["id"]:
            tariff = query_one("SELECT * FROM tariffs WHERE id = ?", (rrow["tariff_id"],))
            if tariff:
                preview = calculate_bill_breakdown(rrow["previous_reading"], rrow["current_reading"], dict(tariff))

    if request.method == "POST":
        reading_id = request.form.get("meter_reading_id", type=int)
        due_days = request.form.get("due_days", type=int) or current_app.config["DUE_DAYS"]
        notes = request.form.get("notes", "").strip()

        rrow = query_one(
            """
            SELECT con.assigned_billing_officer_id
            FROM meter_readings mr
            JOIN connections c ON c.id = mr.connection_id
            JOIN consumers con ON con.id = c.consumer_id
            WHERE mr.id = ?
            """,
            (reading_id,),
        )
        if not rrow:
            flash("Meter reading not found.", "danger")
            return redirect(url_for("billing.generate_bill"))
        if rrow["assigned_billing_officer_id"] != user["id"]:
            abort(403, description="You are not authorized to generate bills for this consumer.")

        try:
            result = generate_bill_from_reading(reading_id, user["id"], due_days=due_days, notes=notes)
            flash(f"Bill {result['bill_number']} generated successfully!", "success")
            return redirect(url_for("billing.bill_detail", bill_id=result["id"]))
        except BillingError as exc:
            flash(str(exc), "danger")
            return redirect(url_for("billing.generate_bill", reading_id=reading_id))

    return render_template(
        "billing/generate_bill.html",
        eligible=eligible,
        selected_id=selected_id,
        preview=preview,
        default_due_days=current_app.config["DUE_DAYS"],
    )


BILL_SORT_OPTIONS = {
    "bill_asc": "b.bill_number COLLATE NOCASE ASC, b.id ASC",
    "bill_desc": "b.bill_number COLLATE NOCASE DESC, b.id DESC",
}


@billing_bp.route("/bills")
@roles_required("billing_officer")
def bills():
    refresh_overdue_bills()
    user = get_current_user()
    search = request.args.get("q", "").strip()
    period = request.args.get("period", "").strip()
    status = request.args.get("status", "").strip()
    sort = request.args.get("sort", "").strip().lower()
    if sort not in BILL_SORT_OPTIONS:
        sort = ""
    order_by_sql = BILL_SORT_OPTIONS.get(sort, "b.billing_period DESC, b.created_at DESC")
    page = request.args.get("page", 1, type=int)

    clauses = ["con.assigned_billing_officer_id = ?"]
    params = [user["id"]]
    if search:
        like = f"%{search}%"
        clauses.append("(b.bill_number LIKE ? OR u.full_name LIKE ? OR con.consumer_code LIKE ? OR c.connection_number LIKE ?)")
        params.extend([like, like, like, like])
    if period:
        clauses.append("b.billing_period = ?")
        params.append(period)
    if status in ("pending", "paid", "overdue", "partial"):
        clauses.append("b.status = ?")
        params.append(status)

    where_sql = " AND ".join(clauses)
    pagination = paginate_query(
        select_sql=f"""
            SELECT b.*, con.consumer_code, u.full_name AS consumer_name, c.connection_number
            FROM bills b
            JOIN consumers con ON con.id = b.consumer_id
            JOIN users u ON u.id = con.user_id
            JOIN connections c ON c.id = b.connection_id
            WHERE {where_sql}
            ORDER BY {order_by_sql}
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
    periods = query_all(
        """
        SELECT DISTINCT b.billing_period FROM bills b
        JOIN consumers con ON con.id = b.consumer_id
        WHERE con.assigned_billing_officer_id = ?
        ORDER BY b.billing_period DESC
        """,
        (user["id"],),
    )
    return render_template(
        "billing/bills.html",
        pagination=pagination,
        search=search,
        period=period,
        status=status,
        sort=sort,
        periods=[p["billing_period"] for p in periods],
    )


@billing_bp.route("/bills/<int:bill_id>")
@roles_required("billing_officer")
def bill_detail(bill_id: int):
    refresh_overdue_bills()
    user = get_current_user()
    bill = get_bill_with_details(bill_id)
    if not bill:
        abort(404, description="Bill not found.")
    if bill["assigned_billing_officer_id"] != user["id"]:
        abort(403, description="You are not authorized to access this bill.")
    breakdown = json.loads(bill["breakdown_json"])
    payments = query_all("SELECT * FROM payments WHERE bill_id = ? ORDER BY payment_date DESC", (bill_id,))
    return render_template("billing/bill_detail.html", bill=bill, breakdown=breakdown, payments=payments)


@billing_bp.route("/bills/<int:bill_id>/pdf")
@roles_required("billing_officer")
def bill_pdf(bill_id: int):
    user = get_current_user()
    bill = get_bill_with_details(bill_id)
    if not bill:
        abort(404, description="Bill not found.")
    if bill["assigned_billing_officer_id"] != user["id"]:
        abort(403, description="You are not authorized to export this bill.")
    payments = query_all("SELECT * FROM payments WHERE bill_id = ? ORDER BY payment_date DESC", (bill_id,))
    pdf_buf = generate_bill_pdf(bill, payments, current_app.config["CURRENCY_PDF_PREFIX"])
    return send_file(
        pdf_buf,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"{bill['bill_number']}.pdf",
    )


@billing_bp.route("/bills/export-csv")
@roles_required("billing_officer")
def export_bills_csv():
    user = get_current_user()
    period = request.args.get("period", "").strip()
    status = request.args.get("status", "").strip()
    clauses = ["con.assigned_billing_officer_id = ?"]
    params = [user["id"]]
    if period:
        clauses.append("b.billing_period = ?")
        params.append(period)
    if status in ("pending", "paid", "overdue", "partial"):
        clauses.append("b.status = ?")
        params.append(status)

    where_sql = " AND ".join(clauses)
    rows = query_all(
        f"""
        SELECT b.bill_number, b.billing_period, con.consumer_code, u.full_name,
               c.connection_number, b.previous_reading, b.current_reading, b.units_consumed,
               b.energy_charge, b.fixed_charge, b.additional_charge, b.tax_amount,
               b.late_fee, b.total_amount, b.amount_paid, b.status, b.issue_date, b.due_date
        FROM bills b
        JOIN consumers con ON con.id = b.consumer_id
        JOIN users u ON u.id = con.user_id
        JOIN connections c ON c.id = b.connection_id
        WHERE {where_sql}
        ORDER BY b.billing_period DESC, b.bill_number ASC
        """,
        tuple(params),
    )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Bill Number", "Billing Period", "Consumer Code", "Consumer Name", "Connection",
        "Prev Reading", "Curr Reading", "Units (kWh)", "Energy Charge", "Fixed Charge",
        "Additional Charge", "Tax", "Late Fee", "Total Amount", "Amount Paid",
        "Status", "Issue Date", "Due Date",
    ])
    for r in rows:
        writer.writerow([
            r["bill_number"], r["billing_period"], r["consumer_code"], r["full_name"],
            r["connection_number"], r["previous_reading"], r["current_reading"],
            r["units_consumed"], r["energy_charge"], r["fixed_charge"], r["additional_charge"],
            r["tax_amount"], r["late_fee"], r["total_amount"], r["amount_paid"],
            r["status"], r["issue_date"], r["due_date"],
        ])

    filename = f"powergrid_bills_{period or 'all'}.csv"
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@billing_bp.route("/payments")
@roles_required("billing_officer")
def payments():
    user = get_current_user()
    status = request.args.get("status", "").strip()
    clauses = ["con.assigned_billing_officer_id = ?"]
    params = [user["id"]]
    if status in ("Pending", "Paid", "Failed"):
        clauses.append("p.status = ?")
        params.append(status)

    where_sql = " AND ".join(clauses)
    rows = query_all(
        f"""
        SELECT p.*, b.bill_number, b.billing_period, con.consumer_code, u.full_name AS consumer_name
        FROM payments p
        JOIN bills b ON b.id = p.bill_id
        JOIN consumers con ON con.id = p.consumer_id
        JOIN users u ON u.id = con.user_id
        WHERE {where_sql}
        ORDER BY CASE WHEN p.status = 'Pending' THEN 0 ELSE 1 END, p.payment_date DESC
        """,
        tuple(params),
    )
    return render_template("billing/payments.html", payments=rows, status=status)


@billing_bp.route("/payments/record", methods=["GET", "POST"])
@roles_required("billing_officer")
def record_offline_payment():
    refresh_overdue_bills()
    user = get_current_user()
    unpaid_bills = query_all(
        """
        SELECT b.*, con.consumer_code, u.full_name AS consumer_name, c.connection_number
        FROM bills b
        JOIN consumers con ON con.id = b.consumer_id
        JOIN users u ON u.id = con.user_id
        JOIN connections c ON c.id = b.connection_id
        WHERE con.assigned_billing_officer_id = ? AND b.status IN ('pending','overdue','partial')
        ORDER BY b.due_date ASC
        """,
        (user["id"],),
    )
    preselect_bill_id = request.args.get("bill_id", type=int)

    if request.method == "POST":
        bill_id = request.form.get("bill_id", type=int)
        amount = request.form.get("amount", type=float)
        method = request.form.get("payment_method", "cash").strip()
        initial_status = request.form.get("status", "Paid").strip()
        notes = request.form.get("notes", "").strip()

        bill = query_one(
            """
            SELECT b.consumer_id, con.assigned_billing_officer_id
            FROM bills b
            JOIN consumers con ON con.id = b.consumer_id
            WHERE b.id = ?
            """,
            (bill_id,),
        )
        if not bill:
            flash("Selected bill was not found.", "danger")
            return render_template("billing/record_payment.html", bills=unpaid_bills, preselect_bill_id=bill_id), 400
        if bill["assigned_billing_officer_id"] != user["id"]:
            abort(403, description="You are not authorized to record payments for this consumer.")
        if method not in ("cash", "cheque", "bank_transfer"):
            flash("Offline payment method must be cash, cheque, or bank transfer.", "danger")
            return render_template("billing/record_payment.html", bills=unpaid_bills, preselect_bill_id=bill_id), 400
        if initial_status not in ("Pending", "Paid"):
            initial_status = "Pending"

        try:
            result = record_payment(
                bill_id=bill_id,
                consumer_id=bill["consumer_id"],
                amount=amount,
                payment_method=method,
                status=initial_status,
                is_offline=True,
                recorded_by=user["id"],
                verified_by=user["id"] if initial_status == "Paid" else None,
                notes=notes or f"Offline {method.replace('_', ' ')} payment recorded by billing officer.",
            )
            flash(f"Offline payment recorded. Receipt: {result['receipt_number']} ({result['status']}).", "success")
            return redirect(url_for("billing.payments"))
        except BillingError as exc:
            flash(str(exc), "danger")
            return render_template("billing/record_payment.html", bills=unpaid_bills, preselect_bill_id=bill_id), 400

    return render_template("billing/record_payment.html", bills=unpaid_bills, preselect_bill_id=preselect_bill_id)


@billing_bp.route("/payments/<int:payment_id>/verify", methods=["POST"])
@roles_required("billing_officer")
def verify_payment_route(payment_id: int):
    user = get_current_user()
    payment = query_one(
        """
        SELECT p.id, con.assigned_billing_officer_id
        FROM payments p
        JOIN consumers con ON con.id = p.consumer_id
        WHERE p.id = ?
        """,
        (payment_id,),
    )
    if not payment:
        abort(404, description="Payment not found.")
    if payment["assigned_billing_officer_id"] != user["id"]:
        abort(403, description="You are not authorized to verify this payment.")

    new_status = request.form.get("status", "Paid").strip()
    try:
        verify_payment(payment_id, user["id"], new_status=new_status)
        flash(f"Payment marked as {new_status}.", "success")
    except BillingError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("billing.payments"))


@billing_bp.route("/statements")
@roles_required("billing_officer")
def statements():
    user = get_current_user()
    period = request.args.get("period", "").strip()
    periods = query_all(
        """
        SELECT DISTINCT b.billing_period FROM bills b
        JOIN consumers con ON con.id = b.consumer_id
        WHERE con.assigned_billing_officer_id = ?
        ORDER BY b.billing_period DESC
        """,
        (user["id"],),
    )
    selected_period = period or (periods[0]["billing_period"] if periods else date.today().strftime("%Y-%m"))
    rows = query_all(
        """
        SELECT b.*, con.consumer_code, u.full_name AS consumer_name, c.connection_number
        FROM bills b
        JOIN consumers con ON con.id = b.consumer_id
        JOIN users u ON u.id = con.user_id
        JOIN connections c ON c.id = b.connection_id
        WHERE con.assigned_billing_officer_id = ? AND b.billing_period = ?
        ORDER BY u.full_name
        """,
        (user["id"], selected_period),
    )
    summary = {
        "count": len(rows),
        "units": round(sum(float(r["units_consumed"]) for r in rows), 2),
        "billed": round(sum(float(r["total_amount"]) for r in rows), 2),
        "collected": round(sum(float(r["amount_paid"]) for r in rows), 2),
        "late_fees": round(sum(float(r["late_fee"]) for r in rows), 2),
    }
    return render_template(
        "billing/statements.html",
        rows=rows,
        summary=summary,
        selected_period=selected_period,
        periods=[p["billing_period"] for p in periods],
    )


@billing_bp.route("/analytics")
@roles_required("billing_officer")
def analytics():
    user = get_current_user()
    oid = user["id"]
    charts = {
        "monthly_revenue": chart_monthly_revenue(officer_id=oid),
        "billing_collections": chart_monthly_billing_collections(officer_id=oid),
        "paid_vs_unpaid": chart_paid_vs_unpaid_bills(officer_id=oid),
        "highest_consumption": chart_highest_consumption(limit=8, officer_id=oid),
    }
    return render_template("billing/analytics.html", charts=charts)
