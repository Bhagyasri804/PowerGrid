"""Electricity billing calculation, validation, generation, and payment service."""

import json
import secrets
from datetime import date, datetime, timedelta

from database import get_db, query_all, query_one
from services.notification_service import create_notification, notify_admins


class BillingError(ValueError):
    """Raised when a billing validation or business rule fails."""


def parse_slabs(slabs_json: str) -> list[dict]:
    """Parse and validate tariff slabs JSON sorted by min_units."""
    try:
        slabs = json.loads(slabs_json) if isinstance(slabs_json, str) else list(slabs_json)
    except (TypeError, json.JSONDecodeError) as exc:
        raise BillingError("Tariff slabs must be valid JSON.") from exc

    if not isinstance(slabs, list) or not slabs:
        raise BillingError("At least one tariff slab is required.")

    cleaned = []
    for idx, slab in enumerate(slabs, start=1):
        try:
            min_u = float(slab.get("min_units", 0))
            raw_max = slab.get("max_units")
            max_u = None if raw_max in (None, "", "null") else float(raw_max)
            rate = float(slab.get("rate"))
        except (TypeError, ValueError, AttributeError) as exc:
            raise BillingError(f"Slab #{idx} contains invalid numeric values.") from exc

        if min_u < 0:
            raise BillingError(f"Slab #{idx} minimum units cannot be negative.")
        if max_u is not None and max_u <= min_u:
            raise BillingError(f"Slab #{idx} maximum units must exceed minimum units.")
        if rate < 0:
            raise BillingError(f"Slab #{idx} rate cannot be negative.")

        cleaned.append(
            {
                "min_units": round(min_u, 2),
                "max_units": None if max_u is None else round(max_u, 2),
                "rate": round(rate, 4),
            }
        )

    cleaned.sort(key=lambda s: s["min_units"])
    for i in range(len(cleaned) - 1):
        if cleaned[i]["max_units"] is None:
            raise BillingError("Only the final tariff slab can have an open-ended maximum.")
        if cleaned[i + 1]["min_units"] < cleaned[i]["max_units"]:
            raise BillingError("Tariff slabs must not overlap.")
    return cleaned


def validate_meter_reading(previous_reading: float, current_reading: float) -> float:
    """Validate readings and return non-negative consumption units."""
    try:
        prev_val = float(previous_reading)
        curr_val = float(current_reading)
    except (TypeError, ValueError) as exc:
        raise BillingError("Meter readings must be valid numbers.") from exc

    if prev_val < 0 or curr_val < 0:
        raise BillingError("Meter readings cannot be negative.")
    if curr_val < prev_val:
        raise BillingError(
            f"Current reading ({curr_val:.2f}) cannot be lower than previous reading ({prev_val:.2f})."
        )
    return round(curr_val - prev_val, 2)


def calculate_bill_breakdown(
    previous_reading: float,
    current_reading: float,
    tariff: dict,
    late_fee: float = 0.0,
) -> dict:
    """Calculate slab-based electricity charges and full breakdown from tariff settings."""
    units_consumed = validate_meter_reading(previous_reading, current_reading)
    slabs = parse_slabs(tariff["slabs_json"])

    remaining = units_consumed
    prev_upper = 0.0
    slab_breakdown = []
    energy_charge = 0.0

    for slab in slabs:
        if remaining <= 0:
            break
        min_u = slab["min_units"]
        max_u = slab["max_units"]
        rate = slab["rate"]

        if max_u is None:
            slab_units = remaining
            label = f"{int(min_u) if min_u.is_integer() else min_u}+ kWh"
        else:
            # Handle both 0-100 / 101-300 and 0-100 / 100-300 slab definitions seamlessly.
            lower = prev_upper if prev_upper > 0 and min_u == prev_upper + 1 else min_u
            if prev_upper == 0 and min_u == 0:
                lower = 0.0
            capacity = max(0.0, max_u - lower)
            slab_units = min(remaining, capacity)
            prev_upper = max_u
            lo_str = int(min_u) if min_u.is_integer() else min_u
            hi_str = int(max_u) if max_u.is_integer() else max_u
            label = f"{lo_str} - {hi_str} kWh"

        slab_units = round(slab_units, 2)
        if slab_units <= 0:
            continue
        amount = round(slab_units * rate, 2)
        energy_charge += amount
        slab_breakdown.append(
            {
                "label": label,
                "min_units": min_u,
                "max_units": max_u,
                "units": slab_units,
                "rate": rate,
                "amount": amount,
            }
        )
        remaining = round(remaining - slab_units, 2)

    energy_charge = round(energy_charge, 2)
    fixed_charge = round(float(tariff["fixed_charge"] or 0), 2)
    additional_charge = round(float(tariff["additional_charge_amount"] or 0), 2)
    additional_label = tariff["additional_charge_label"] or "Additional Charges"
    tax_percent = round(float(tariff["tax_percent"] or 0), 2)

    subtotal = round(energy_charge + fixed_charge + additional_charge, 2)
    tax_amount = round(subtotal * (tax_percent / 100.0), 2)
    late_fee = round(max(0.0, float(late_fee or 0)), 2)
    total_amount = round(subtotal + tax_amount + late_fee, 2)

    return {
        "tariff_id": tariff["id"],
        "tariff_name": tariff["name"],
        "connection_type": tariff["connection_type"],
        "previous_reading": round(float(previous_reading), 2),
        "current_reading": round(float(current_reading), 2),
        "units_consumed": units_consumed,
        "slabs": slab_breakdown,
        "energy_charge": energy_charge,
        "fixed_charge": fixed_charge,
        "additional_charge_label": additional_label,
        "additional_charge": additional_charge,
        "subtotal": subtotal,
        "tax_percent": tax_percent,
        "tax_amount": tax_amount,
        "late_fee_percent": float(tariff["late_fee_percent"] or 0),
        "late_fee_fixed": float(tariff["late_fee_fixed"] or 0),
        "grace_days": int(tariff["grace_days"] or 0),
        "late_fee": late_fee,
        "total_amount": total_amount,
    }


def compute_late_fee_for_bill(bill_row, as_of_date: date | None = None) -> float:
    """Compute late fee based on tariff configuration if bill is past due + grace period."""
    if not bill_row or bill_row["status"] in ("paid", "cancelled"):
        return round(float(bill_row["late_fee"] or 0), 2) if bill_row else 0.0

    today = as_of_date or date.today()
    due_date = date.fromisoformat(bill_row["due_date"])
    tariff = query_one(
        "SELECT late_fee_percent, late_fee_fixed, grace_days FROM tariffs WHERE id = ?",
        (bill_row["tariff_id"],),
    )
    if not tariff:
        return round(float(bill_row["late_fee"] or 0), 2)

    grace_days = int(tariff["grace_days"] or 0)
    if today <= due_date + timedelta(days=grace_days):
        return 0.0

    base_amount = (
        float(bill_row["energy_charge"])
        + float(bill_row["fixed_charge"])
        + float(bill_row["additional_charge"])
        + float(bill_row["tax_amount"])
    )
    unpaid_base = max(0.0, base_amount - float(bill_row["amount_paid"] or 0))
    fee = unpaid_base * (float(tariff["late_fee_percent"] or 0) / 100.0) + float(
        tariff["late_fee_fixed"] or 0
    )
    return round(fee, 2)


def refresh_overdue_bills(db=None) -> int:
    """Update pending/partial bills past due date to overdue and apply late fees."""
    conn = db or get_db()
    today_str = date.today().isoformat()
    today = date.today()
    rows = conn.execute(
        """
        SELECT b.*, t.late_fee_percent, t.late_fee_fixed, t.grace_days
        FROM bills b
        JOIN tariffs t ON t.id = b.tariff_id
        WHERE b.status IN ('pending', 'partial', 'overdue')
          AND b.due_date < ?
        """,
        (today_str,),
    ).fetchall()

    updated = 0
    for row in rows:
        due = date.fromisoformat(row["due_date"])
        grace = int(row["grace_days"] or 0)
        base_total = round(
            float(row["energy_charge"])
            + float(row["fixed_charge"])
            + float(row["additional_charge"])
            + float(row["tax_amount"]),
            2,
        )
        new_late_fee = 0.0
        if today > due + timedelta(days=grace):
            unpaid_base = max(0.0, base_total - float(row["amount_paid"] or 0))
            new_late_fee = round(
                unpaid_base * (float(row["late_fee_percent"] or 0) / 100.0)
                + float(row["late_fee_fixed"] or 0),
                2,
            )
        new_total = round(base_total + new_late_fee, 2)
        new_status = "overdue"
        if float(row["amount_paid"] or 0) >= new_total and new_total > 0:
            new_status = "paid"

        if (
            row["status"] != new_status
            or round(float(row["late_fee"] or 0), 2) != new_late_fee
            or round(float(row["total_amount"] or 0), 2) != new_total
        ):
            breakdown = json.loads(row["breakdown_json"])
            breakdown["late_fee"] = new_late_fee
            breakdown["total_amount"] = new_total
            conn.execute(
                """
                UPDATE bills
                SET late_fee = ?, total_amount = ?, status = ?, breakdown_json = ?,
                    updated_at = datetime('now')
                WHERE id = ?
                """,
                (new_late_fee, new_total, new_status, json.dumps(breakdown), row["id"]),
            )
            updated += 1
    if updated:
        conn.commit()
    return updated


def generate_bill_number(billing_period: str) -> str:
    compact = billing_period.replace("-", "")
    suffix = secrets.token_hex(3).upper()
    return f"PG-BILL-{compact}-{suffix}"


def generate_receipt_number() -> str:
    stamp = datetime.now().strftime("%Y%m%d")
    return f"PG-RCP-{stamp}-{secrets.token_hex(3).upper()}"


def generate_transaction_ref(prefix: str = "TXN") -> str:
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    return f"PG-{prefix}-{stamp}-{secrets.token_hex(3).upper()}"


def generate_bill_from_reading(
    meter_reading_id: int,
    generated_by_user_id: int,
    due_days: int = 15,
    notes: str = "",
) -> dict:
    """Create a final bill from a verified meter reading with duplicate prevention."""
    reading = query_one(
        """
        SELECT mr.*, c.consumer_id, c.tariff_id, c.connection_number,
               con.user_id AS consumer_user_id, con.consumer_code
        FROM meter_readings mr
        JOIN connections c ON c.id = mr.connection_id
        JOIN consumers con ON con.id = c.consumer_id
        WHERE mr.id = ?
        """,
        (meter_reading_id,),
    )
    if not reading:
        raise BillingError("Meter reading not found.")
    if reading["status"] != "verified":
        raise BillingError("Only verified meter readings can generate final electricity bills.")

    existing = query_one(
        "SELECT id, bill_number FROM bills WHERE connection_id = ? AND billing_period = ?",
        (reading["connection_id"], reading["billing_period"]),
    )
    if existing:
        raise BillingError(
            f"A bill ({existing['bill_number']}) already exists for connection "
            f"{reading['connection_number']} and period {reading['billing_period']}."
        )

    tariff = query_one("SELECT * FROM tariffs WHERE id = ?", (reading["tariff_id"],))
    if not tariff:
        raise BillingError("Assigned tariff plan was not found.")

    breakdown = calculate_bill_breakdown(
        previous_reading=reading["previous_reading"],
        current_reading=reading["current_reading"],
        tariff=dict(tariff),
        late_fee=0.0,
    )

    issue_date = date.today()
    due_date = issue_date + timedelta(days=max(1, int(due_days or 15)))
    bill_number = generate_bill_number(reading["billing_period"])

    db = get_db()
    cur = db.execute(
        """
        INSERT INTO bills (
            bill_number, connection_id, consumer_id, meter_reading_id, tariff_id,
            billing_period, issue_date, due_date, previous_reading, current_reading,
            units_consumed, energy_charge, fixed_charge, additional_charge,
            tax_amount, late_fee, total_amount, amount_paid, breakdown_json,
            status, generated_by, notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 'pending', ?, ?)
        """,
        (
            bill_number,
            reading["connection_id"],
            reading["consumer_id"],
            reading["id"],
            tariff["id"],
            reading["billing_period"],
            issue_date.isoformat(),
            due_date.isoformat(),
            breakdown["previous_reading"],
            breakdown["current_reading"],
            breakdown["units_consumed"],
            breakdown["energy_charge"],
            breakdown["fixed_charge"],
            breakdown["additional_charge"],
            breakdown["tax_amount"],
            breakdown["late_fee"],
            breakdown["total_amount"],
            json.dumps(breakdown),
            generated_by_user_id,
            notes.strip(),
        ),
    )
    bill_id = cur.lastrowid
    db.commit()

    create_notification(
        user_id=reading["consumer_user_id"],
        title=f"New Electricity Bill Generated ({reading['billing_period']})",
        message=(
            f"Bill {bill_number} for {breakdown['units_consumed']:.2f} kWh "
            f"amounting to {breakdown['total_amount']:.2f} is due on {due_date.isoformat()}."
        ),
        category="bill",
        link_url=f"/consumer/bills/{bill_id}",
    )

    return {"id": bill_id, "bill_number": bill_number, "breakdown": breakdown}


def recalculate_bill_payment_status(bill_id: int) -> None:
    """Recompute bill.amount_paid and bill.status strictly from Paid payments."""
    db = get_db()
    bill = query_one("SELECT * FROM bills WHERE id = ?", (bill_id,))
    if not bill or bill["status"] == "cancelled":
        return

    paid_row = query_one(
        "SELECT COALESCE(SUM(amount), 0) AS total_paid FROM payments WHERE bill_id = ? AND status = 'Paid'",
        (bill_id,),
    )
    total_paid = round(float(paid_row["total_paid"] or 0), 2)
    total_due = round(float(bill["total_amount"]), 2)

    if total_paid >= total_due and total_due >= 0:
        status = "paid"
    elif total_paid > 0:
        status = "overdue" if bill["due_date"] < date.today().isoformat() else "partial"
    else:
        status = "overdue" if bill["due_date"] < date.today().isoformat() else "pending"

    db.execute(
        "UPDATE bills SET amount_paid = ?, status = ?, updated_at = datetime('now') WHERE id = ?",
        (total_paid, status, bill_id),
    )
    db.commit()


def record_payment(
    bill_id: int,
    consumer_id: int,
    amount: float,
    payment_method: str,
    status: str = "Paid",
    is_offline: bool = False,
    recorded_by: int | None = None,
    verified_by: int | None = None,
    notes: str = "",
) -> dict:
    """Record a simulated online or offline payment and update bill balance."""
    bill = query_one(
        """
        SELECT b.*, c.user_id AS consumer_user_id
        FROM bills b
        JOIN consumers c ON c.id = b.consumer_id
        WHERE b.id = ?
        """,
        (bill_id,),
    )
    if not bill:
        raise BillingError("Bill not found.")
    if bill["consumer_id"] != consumer_id:
        raise BillingError("Bill does not belong to the specified consumer.")
    if bill["status"] == "cancelled":
        raise BillingError("Cannot pay a cancelled bill.")

    try:
        pay_amount = round(float(amount), 2)
    except (TypeError, ValueError) as exc:
        raise BillingError("Payment amount must be a valid number.") from exc

    balance = round(max(0.0, float(bill["total_amount"]) - float(bill["amount_paid"])), 2)
    if balance <= 0:
        raise BillingError("This bill is already fully paid.")
    if pay_amount <= 0:
        raise BillingError("Payment amount must be greater than zero.")
    if pay_amount > balance + 0.01:
        raise BillingError(f"Payment amount ({pay_amount:.2f}) exceeds remaining balance ({balance:.2f}).")

    valid_methods = {
        "simulated_card",
        "simulated_upi",
        "simulated_netbanking",
        "cash",
        "cheque",
        "bank_transfer",
    }
    if payment_method not in valid_methods:
        raise BillingError("Unsupported payment method selected.")

    valid_statuses = {"Pending", "Paid", "Failed"}
    if status not in valid_statuses:
        raise BillingError("Invalid payment status.")

    receipt_number = generate_receipt_number()
    tx_prefix = "OFF" if is_offline else "SIM"
    transaction_ref = generate_transaction_ref(tx_prefix)
    verified_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S") if verified_by else None

    db = get_db()
    cur = db.execute(
        """
        INSERT INTO payments (
            receipt_number, bill_id, consumer_id, amount, payment_method,
            transaction_ref, status, is_offline, recorded_by, verified_by,
            verified_at, notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            receipt_number,
            bill_id,
            consumer_id,
            pay_amount,
            payment_method,
            transaction_ref,
            status,
            1 if is_offline else 0,
            recorded_by,
            verified_by,
            verified_at,
            notes.strip(),
        ),
    )
    payment_id = cur.lastrowid
    db.commit()

    recalculate_bill_payment_status(bill_id)

    if status == "Paid":
        create_notification(
            user_id=bill["consumer_user_id"],
            title=f"Payment Received ({receipt_number})",
            message=f"Payment of {pay_amount:.2f} for bill {bill['bill_number']} has been confirmed.",
            category="payment",
            link_url=f"/consumer/bills/{bill_id}",
        )
    elif status == "Failed":
        create_notification(
            user_id=bill["consumer_user_id"],
            title=f"Payment Failed ({bill['bill_number']})",
            message=f"Simulated payment attempt of {pay_amount:.2f} failed. Please retry.",
            category="payment",
            link_url=f"/consumer/bills/{bill_id}/pay",
        )
    else:
        notify_admins(
            title=f"Pending Payment Recorded ({receipt_number})",
            message=f"Offline payment of {pay_amount:.2f} recorded for bill {bill['bill_number']} awaits verification.",
            category="payment",
            link_url="/admin/payments",
        )

    return {
        "id": payment_id,
        "receipt_number": receipt_number,
        "transaction_ref": transaction_ref,
        "status": status,
        "amount": pay_amount,
    }


def verify_payment(payment_id: int, verifier_user_id: int, new_status: str = "Paid") -> None:
    """Verify (mark Paid or Failed) a recorded payment and update parent bill."""
    if new_status not in ("Paid", "Failed"):
        raise BillingError("Verification status must be Paid or Failed.")
    payment = query_one(
        """
        SELECT p.*, b.bill_number, c.user_id AS consumer_user_id
        FROM payments p
        JOIN bills b ON b.id = p.bill_id
        JOIN consumers c ON c.id = p.consumer_id
        WHERE p.id = ?
        """,
        (payment_id,),
    )
    if not payment:
        raise BillingError("Payment record not found.")

    db = get_db()
    db.execute(
        """
        UPDATE payments
        SET status = ?, verified_by = ?, verified_at = datetime('now')
        WHERE id = ?
        """,
        (new_status, verifier_user_id, payment_id),
    )
    db.commit()

    recalculate_bill_payment_status(payment["bill_id"])

    create_notification(
        user_id=payment["consumer_user_id"],
        title=f"Payment {new_status} ({payment['receipt_number']})",
        message=f"Your payment of {payment['amount']:.2f} for bill {payment['bill_number']} is now {new_status}.",
        category="payment",
        link_url=f"/consumer/bills/{payment['bill_id']}",
    )


def get_bill_with_details(bill_id: int):
    row = query_one(
        """
        SELECT b.*,
               con.consumer_code, con.address AS consumer_address, con.city AS consumer_city,
               con.state AS consumer_state, con.postal_code AS consumer_postal_code,
               con.service_area, con.assigned_billing_officer_id,
               u.full_name AS consumer_name, u.email AS consumer_email, u.phone AS consumer_phone,
               u.id AS consumer_user_id,
               c.connection_number, c.connection_type, c.sanctioned_load_kw,
               c.supply_voltage, c.service_address,
               m.meter_number, m.meter_type,
               t.name AS tariff_name, t.late_fee_percent, t.late_fee_fixed, t.grace_days,
               gu.full_name AS generated_by_name
        FROM bills b
        JOIN consumers con ON con.id = b.consumer_id
        JOIN users u ON u.id = con.user_id
        JOIN connections c ON c.id = b.connection_id
        LEFT JOIN meters m ON m.connection_id = c.id
        JOIN tariffs t ON t.id = b.tariff_id
        LEFT JOIN users gu ON gu.id = b.generated_by
        WHERE b.id = ?
        """,
        (bill_id,),
    )
    return row
