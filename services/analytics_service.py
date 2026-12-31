"""Analytics and Chart.js dataset queries backed strictly by SQLite records."""

from database import query_all, query_one


def get_admin_kpis() -> dict:
    """Return real-time KPI counts for the Admin Dashboard."""
    total_consumers = query_one("SELECT COUNT(*) AS c FROM consumers")["c"]
    total_technicians = query_one("SELECT COUNT(*) AS c FROM technicians")["c"]
    total_connections = query_one("SELECT COUNT(*) AS c FROM connections")["c"]
    total_bills = query_one("SELECT COUNT(*) AS c FROM bills")["c"]
    total_revenue = query_one(
        "SELECT COALESCE(SUM(amount), 0) AS s FROM payments WHERE status = 'Paid'"
    )["s"]
    pending_complaints = query_one(
        "SELECT COUNT(*) AS c FROM complaints WHERE status IN ('Pending', 'Assigned', 'In Progress')"
    )["c"]
    pending_maintenance = query_one(
        "SELECT COUNT(*) AS c FROM maintenance_records WHERE status IN ('Pending', 'Assigned', 'In Progress')"
    )["c"]
    latest_period_row = query_one(
        "SELECT MAX(billing_period) AS p FROM meter_readings"
    )
    latest_period = latest_period_row["p"] if latest_period_row else None
    monthly_consumption = 0.0
    if latest_period:
        monthly_consumption = query_one(
            "SELECT COALESCE(SUM(consumption_units), 0) AS s FROM meter_readings WHERE billing_period = ?",
            (latest_period,),
        )["s"]

    return {
        "total_consumers": int(total_consumers),
        "total_technicians": int(total_technicians),
        "total_connections": int(total_connections),
        "total_bills": int(total_bills),
        "total_revenue": round(float(total_revenue or 0), 2),
        "pending_complaints": int(pending_complaints),
        "pending_maintenance": int(pending_maintenance),
        "latest_period": latest_period or "N/A",
        "monthly_consumption": round(float(monthly_consumption or 0), 2),
    }


def chart_monthly_consumption(consumer_id: int | None = None, officer_id: int | None = None) -> dict:
    """Monthly electricity consumption (kWh)."""
    clauses = ["1=1"]
    params = []
    if consumer_id is not None:
        clauses.append("c.consumer_id = ?")
        params.append(consumer_id)
    if officer_id is not None:
        clauses.append("con.assigned_billing_officer_id = ?")
        params.append(officer_id)
    where_sql = " AND ".join(clauses)
    rows = query_all(
        f"""
        SELECT mr.billing_period AS label, ROUND(SUM(mr.consumption_units), 2) AS total
        FROM meter_readings mr
        JOIN connections c ON c.id = mr.connection_id
        JOIN consumers con ON con.id = c.consumer_id
        WHERE {where_sql}
        GROUP BY mr.billing_period
        ORDER BY mr.billing_period ASC
        LIMIT 12
        """,
        tuple(params),
    )
    return {
        "labels": [r["label"] for r in rows],
        "values": [float(r["total"] or 0) for r in rows],
    }


def chart_monthly_revenue(officer_id: int | None = None) -> dict:
    """Monthly revenue collected from Paid payments."""
    clauses = ["p.status = 'Paid'"]
    params = []
    if officer_id is not None:
        clauses.append("con.assigned_billing_officer_id = ?")
        params.append(officer_id)
    where_sql = " AND ".join(clauses)
    rows = query_all(
        f"""
        SELECT strftime('%Y-%m', p.payment_date) AS label, ROUND(SUM(p.amount), 2) AS total
        FROM payments p
        JOIN consumers con ON con.id = p.consumer_id
        WHERE {where_sql}
        GROUP BY strftime('%Y-%m', p.payment_date)
        ORDER BY label ASC
        LIMIT 12
        """,
        tuple(params),
    )
    return {
        "labels": [r["label"] for r in rows],
        "values": [float(r["total"] or 0) for r in rows],
    }


def chart_paid_vs_unpaid_bills(officer_id: int | None = None) -> dict:
    """Distribution of paid vs unpaid/overdue/partial bills."""
    clauses = ["b.status != 'cancelled'"]
    params = []
    if officer_id is not None:
        clauses.append("con.assigned_billing_officer_id = ?")
        params.append(officer_id)
    where_sql = " AND ".join(clauses)
    rows = query_all(
        f"""
        SELECT
            CASE
                WHEN b.status = 'paid' THEN 'Paid'
                WHEN b.status = 'overdue' THEN 'Overdue'
                WHEN b.status = 'partial' THEN 'Partial'
                ELSE 'Pending'
            END AS label,
            COUNT(*) AS cnt
        FROM bills b
        JOIN consumers con ON con.id = b.consumer_id
        WHERE {where_sql}
        GROUP BY label
        """,
        tuple(params),
    )
    return {
        "labels": [r["label"] for r in rows],
        "values": [int(r["cnt"]) for r in rows],
    }


def chart_connection_categories() -> dict:
    rows = query_all(
        """
        SELECT connection_type AS label, COUNT(*) AS cnt
        FROM connections
        GROUP BY connection_type
        ORDER BY cnt DESC
        """
    )
    return {
        "labels": [r["label"].title() for r in rows],
        "values": [int(r["cnt"]) for r in rows],
    }


def chart_complaint_statuses() -> dict:
    rows = query_all(
        """
        SELECT status AS label, COUNT(*) AS cnt
        FROM complaints
        GROUP BY status
        ORDER BY cnt DESC
        """
    )
    return {
        "labels": [r["label"] for r in rows],
        "values": [int(r["cnt"]) for r in rows],
    }


def chart_technician_assignment_status(technician_id: int | None = None) -> dict:
    clauses = ["1=1"]
    params = []
    if technician_id is not None:
        clauses.append("technician_id = ?")
        params.append(technician_id)
    where_sql = " AND ".join(clauses)
    rows = query_all(
        f"""
        SELECT status AS label, COUNT(*) AS cnt
        FROM maintenance_records
        WHERE {where_sql}
        GROUP BY status
        ORDER BY cnt DESC
        """,
        tuple(params),
    )
    return {
        "labels": [r["label"] for r in rows],
        "values": [int(r["cnt"]) for r in rows],
    }


def chart_monthly_billing_collections(officer_id: int | None = None) -> dict:
    """Compare billed amount vs collected amount by billing period."""
    clauses = ["b.status != 'cancelled'"]
    params = []
    if officer_id is not None:
        clauses.append("con.assigned_billing_officer_id = ?")
        params.append(officer_id)
    where_sql = " AND ".join(clauses)
    rows = query_all(
        f"""
        SELECT b.billing_period AS label,
               ROUND(SUM(b.total_amount), 2) AS billed,
               ROUND(SUM(b.amount_paid), 2) AS collected
        FROM bills b
        JOIN consumers con ON con.id = b.consumer_id
        WHERE {where_sql}
        GROUP BY b.billing_period
        ORDER BY b.billing_period ASC
        LIMIT 12
        """,
        tuple(params),
    )
    return {
        "labels": [r["label"] for r in rows],
        "billed": [float(r["billed"] or 0) for r in rows],
        "collected": [float(r["collected"] or 0) for r in rows],
    }


def chart_highest_consumption(limit: int = 8, officer_id: int | None = None) -> dict:
    """Highest electricity consumption consumers across recorded readings."""
    clauses = ["1=1"]
    params = []
    if officer_id is not None:
        clauses.append("con.assigned_billing_officer_id = ?")
        params.append(officer_id)
    params.append(limit)
    where_sql = " AND ".join(clauses)
    rows = query_all(
        f"""
        SELECT u.full_name || ' (' || con.consumer_code || ')' AS label,
               ROUND(SUM(mr.consumption_units), 2) AS total
        FROM meter_readings mr
        JOIN connections c ON c.id = mr.connection_id
        JOIN consumers con ON con.id = c.consumer_id
        JOIN users u ON u.id = con.user_id
        WHERE {where_sql}
        GROUP BY con.id
        ORDER BY total DESC
        LIMIT ?
        """,
        tuple(params),
    )
    return {
        "labels": [r["label"] for r in rows],
        "values": [float(r["total"] or 0) for r in rows],
    }


def get_consumer_growth_report():
    return query_all(
        """
        SELECT strftime('%Y-%m', created_at) AS month,
               COUNT(*) AS new_consumers,
               SUM(CASE WHEN status = 'active' THEN 1 ELSE 0 END) AS active_consumers
        FROM consumers
        GROUP BY strftime('%Y-%m', created_at)
        ORDER BY month ASC
        """
    )


def get_technician_performance_report():
    return query_all(
        """
        SELECT t.id, t.employee_code, u.full_name, t.service_area, t.status,
               COUNT(m.id) AS total_tasks,
               SUM(CASE WHEN m.status = 'Completed' THEN 1 ELSE 0 END) AS completed_tasks,
               SUM(CASE WHEN m.status IN ('Pending', 'Assigned', 'In Progress') THEN 1 ELSE 0 END) AS open_tasks,
               SUM(CASE WHEN m.status = 'Rejected' THEN 1 ELSE 0 END) AS rejected_tasks,
               (SELECT COUNT(*) FROM meter_readings mr WHERE mr.recorded_by = t.user_id) AS readings_recorded
        FROM technicians t
        JOIN users u ON u.id = t.user_id
        LEFT JOIN maintenance_records m ON m.technician_id = t.id
        GROUP BY t.id
        ORDER BY completed_tasks DESC, total_tasks DESC
        """
    )


def get_monthly_consumption_report():
    return query_all(
        """
        SELECT billing_period,
               COUNT(*) AS readings_count,
               ROUND(SUM(consumption_units), 2) AS total_units,
               ROUND(AVG(consumption_units), 2) AS avg_units,
               ROUND(MAX(consumption_units), 2) AS max_units
        FROM meter_readings
        GROUP BY billing_period
        ORDER BY billing_period DESC
        """
    )


def get_monthly_revenue_report():
    return query_all(
        """
        SELECT b.billing_period,
               COUNT(*) AS bill_count,
               ROUND(SUM(b.total_amount), 2) AS total_billed,
               ROUND(SUM(b.amount_paid), 2) AS total_collected,
               ROUND(SUM(b.total_amount - b.amount_paid), 2) AS outstanding,
               ROUND(SUM(b.late_fee), 2) AS total_late_fees
        FROM bills b
        WHERE b.status != 'cancelled'
        GROUP BY b.billing_period
        ORDER BY b.billing_period DESC
        """
    )


def get_complaint_status_report():
    return query_all(
        """
        SELECT category, status, COUNT(*) AS total
        FROM complaints
        GROUP BY category, status
        ORDER BY category ASC, status ASC
        """
    )
