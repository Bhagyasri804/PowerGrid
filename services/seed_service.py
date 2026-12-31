"""Explicit sample-data initializer for PowerGrid (never runs automatically on startup)."""

import json
import random
from datetime import date, datetime, timedelta
from werkzeug.security import generate_password_hash

from database import get_db
from services.billing_service import calculate_bill_breakdown


def _month_offset(base: date, offset_months: int) -> str:
    year = base.year
    month = base.month + offset_months
    while month <= 0:
        month += 12
        year -= 1
    while month > 12:
        month -= 12
        year += 1
    return f"{year:04d}-{month:02d}"


def seed_sample_data(force: bool = False) -> dict:
    """Populate SQLite database with realistic demo records when explicitly invoked."""
    db = get_db()
    existing_users = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if existing_users > 0 and not force:
        return {"skipped": True, "reason": "Database already contains users. Use --force only on an empty DB or reset explicitly."}

    rng = random.Random(42)
    today = date.today()

    # 1. Users: 1 Admin, 2 Billing Officers, 3 Technicians, 12 Consumers
    admin_id = db.execute(
        """
        INSERT INTO users (username, email, password_hash, full_name, phone, role, is_active)
        VALUES (?, ?, ?, ?, ?, 'admin', 1)
        """,
        ("admin", "admin@powergrid.local", generate_password_hash("Admin@123"), "Arjun Mehta", "9800000001"),
    ).lastrowid

    billing_officers = []
    officer_specs = [
        ("billing1", "priya.sharma@powergrid.local", "Priya Sharma", "9800000011"),
        ("billing2", "rohit.verma@powergrid.local", "Rohit Verma", "9800000012"),
    ]
    for uname, email, name, phone in officer_specs:
        uid = db.execute(
            """
            INSERT INTO users (username, email, password_hash, full_name, phone, role, is_active)
            VALUES (?, ?, ?, ?, ?, 'billing_officer', 1)
            """,
            (uname, email, generate_password_hash("Billing@123"), name, phone),
        ).lastrowid
        billing_officers.append(uid)

    tech_specs = [
        ("tech1", "vikram.nair@powergrid.local", "Vikram Nair", "9800000021", "EMP-TECH-001", "Smart Metering & Wiring", "North Zone"),
        ("tech2", "kavita.rao@powergrid.local", "Kavita Rao", "9800000022", "EMP-TECH-002", "Grid Faults & Transformers", "Central Zone"),
        ("tech3", "suresh.patel@powergrid.local", "Suresh Patel", "9800000023", "EMP-TECH-003", "Meter Inspection & Calibration", "South Zone"),
    ]
    technicians = []
    for uname, email, name, phone, emp_code, spec, area in tech_specs:
        uid = db.execute(
            """
            INSERT INTO users (username, email, password_hash, full_name, phone, role, is_active)
            VALUES (?, ?, ?, ?, ?, 'technician', 1)
            """,
            (uname, email, generate_password_hash("Tech@123"), name, phone),
        ).lastrowid
        tid = db.execute(
            """
            INSERT INTO technicians (user_id, employee_code, specialization, service_area, phone, status, hired_date)
            VALUES (?, ?, ?, ?, ?, 'active', ?)
            """,
            (uid, emp_code, spec, area, phone, (today - timedelta(days=rng.randint(180, 900))).isoformat()),
        ).lastrowid
        technicians.append({"id": tid, "user_id": uid, "name": name, "area": area})

    # 2. Tariffs
    tariff_specs = [
        (
            "Residential Standard",
            "residential",
            [
                {"min_units": 0, "max_units": 100, "rate": 3.50},
                {"min_units": 101, "max_units": 300, "rate": 5.50},
                {"min_units": 301, "max_units": 500, "rate": 7.50},
                {"min_units": 501, "max_units": None, "rate": 9.20},
            ],
            90.0, "Meter Rent & Fuel Adjustment", 35.0, 5.0, 2.0, 25.0, 5,
            "Standard progressive slab tariff for domestic households.",
        ),
        (
            "Commercial Business",
            "commercial",
            [
                {"min_units": 0, "max_units": 200, "rate": 6.50},
                {"min_units": 201, "max_units": 600, "rate": 8.75},
                {"min_units": 601, "max_units": None, "rate": 11.25},
            ],
            250.0, "Demand & Grid Stability Charge", 120.0, 8.0, 2.5, 50.0, 5,
            "Commercial shops, offices, and small enterprises.",
        ),
        (
            "Industrial Heavy Load",
            "industrial",
            [
                {"min_units": 0, "max_units": 500, "rate": 7.80},
                {"min_units": 501, "max_units": 1500, "rate": 9.60},
                {"min_units": 1501, "max_units": None, "rate": 12.10},
            ],
            800.0, "HT Transformer Maintenance", 350.0, 10.0, 3.0, 150.0, 7,
            "Three-phase manufacturing plants and warehouses.",
        ),
        (
            "Agricultural Subsidized",
            "agricultural",
            [
                {"min_units": 0, "max_units": 300, "rate": 2.10},
                {"min_units": 301, "max_units": None, "rate": 3.40},
            ],
            40.0, "Rural Feeder Maintenance", 15.0, 0.0, 1.0, 0.0, 10,
            "Subsidized irrigation and agricultural feeder plan.",
        ),
    ]
    tariff_map = {}
    for name, ctype, slabs, fixed, add_lbl, add_amt, tax, lf_pct, lf_fix, grace, desc in tariff_specs:
        tid = db.execute(
            """
            INSERT INTO tariffs (
                name, connection_type, slabs_json, fixed_charge,
                additional_charge_label, additional_charge_amount,
                tax_percent, late_fee_percent, late_fee_fixed, grace_days,
                effective_from, is_active, description
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (name, ctype, json.dumps(slabs), fixed, add_lbl, add_amt, tax, lf_pct, lf_fix, grace, "2026-01-01", desc),
        ).lastrowid
        tariff_row = db.execute("SELECT * FROM tariffs WHERE id = ?", (tid,)).fetchone()
        tariff_map[ctype] = dict(tariff_row)

    # 3. 12 Consumers + Connections + Meters
    consumer_specs = [
        ("consumer1", "ananya.desai@example.com", "Ananya Desai", "9810000101", "14 Maple Residency", "Bengaluru", "KA", "560001", "North Zone", "residential", 5.0, 0),
        ("consumer2", "rahul.kulkarni@example.com", "Rahul Kulkarni", "9810000102", "88 Lakeview Avenue", "Bengaluru", "KA", "560002", "Central Zone", "residential", 4.0, 0),
        ("consumer3", "meera.iyer@example.com", "Meera Iyer", "9810000103", "22 Sunrise Towers", "Bengaluru", "KA", "560003", "South Zone", "commercial", 12.0, 0),
        ("consumer4", "karthik.reddy@example.com", "Karthik Reddy", "9810000104", "7 Tech Park Road", "Bengaluru", "KA", "560004", "North Zone", "commercial", 15.0, 0),
        ("consumer5", "neha.gupta@example.com", "Neha Gupta", "9810000105", "301 Green Orchards", "Bengaluru", "KA", "560005", "Central Zone", "residential", 6.0, 0),
        ("consumer6", "dev.malhotra@example.com", "Dev Malhotra", "9810000106", "Plot 19 Industrial Estate", "Bengaluru", "KA", "560006", "South Zone", "industrial", 45.0, 0),
        ("consumer7", "sneha.joshi@example.com", "Sneha Joshi", "9810000107", "55 Heritage Enclave", "Bengaluru", "KA", "560007", "North Zone", "residential", 3.5, 1),
        ("consumer8", "aditya.menon@example.com", "Aditya Menon", "9810000108", "102 Metro Plaza", "Bengaluru", "KA", "560008", "Central Zone", "commercial", 10.0, 1),
        ("consumer9", "pooja.bansal@example.com", "Pooja Bansal", "9810000109", "9 Kaveri Farms", "Bengaluru", "KA", "560009", "South Zone", "agricultural", 7.5, 1),
        ("consumer10", "manish.singh@example.com", "Manish Singh", "9810000110", "44 Industrial Phase II", "Bengaluru", "KA", "560010", "North Zone", "industrial", 60.0, 1),
        ("consumer11", "divya.kapoor@example.com", "Divya Kapoor", "9810000111", "16 Parkside Villas", "Bengaluru", "KA", "560011", "Central Zone", "residential", 5.0, 1),
        ("consumer12", "nikhil.bose@example.com", "Nikhil Bose", "9810000112", "3 Valley Orchards", "Bengaluru", "KA", "560012", "South Zone", "agricultural", 10.0, 1),
    ]

    consumers = []
    for idx, (uname, email, name, phone, addr, city, state, pin, area, cat, load_kw, officer_idx) in enumerate(consumer_specs, start=1):
        created_month = _month_offset(today, -rng.randint(2, 7))
        created_at = f"{created_month}-05 10:00:00"
        uid = db.execute(
            """
            INSERT INTO users (username, email, password_hash, full_name, phone, role, is_active, created_at)
            VALUES (?, ?, ?, ?, ?, 'consumer', 1, ?)
            """,
            (uname, email, generate_password_hash("Consumer@123"), name, phone, created_at),
        ).lastrowid
        con_code = f"CON-{1000 + idx}"
        cid = db.execute(
            """
            INSERT INTO consumers (
                user_id, consumer_code, address, city, state, postal_code,
                service_area, id_proof_number, connection_category, status,
                assigned_billing_officer_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
            """,
            (uid, con_code, addr, city, state, pin, area, f"ID-PG-{202600 + idx}", cat, billing_officers[officer_idx], created_at),
        ).lastrowid

        tariff = tariff_map[cat]
        conn_num = f"PG-CONN-{5000 + idx}"
        voltage = "415V Three Phase" if cat in ("industrial", "commercial") else "230V Single Phase"
        conn_id = db.execute(
            """
            INSERT INTO connections (
                connection_number, consumer_id, tariff_id, connection_type,
                sanctioned_load_kw, supply_voltage, service_address, service_area,
                status, installed_date
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
            """,
            (conn_num, cid, tariff["id"], cat, load_kw, voltage, f"{addr}, {city}", area, f"{created_month}-06"),
        ).lastrowid

        base_reading = round(rng.uniform(1200, 4800), 0)
        meter_status = "faulty" if idx == 5 else "active"
        fault_notes = "Intermittent LCD flicker reported during inspection." if idx == 5 else ""
        meter_type = "smart" if idx % 3 != 0 else "digital"
        meter_id = db.execute(
            """
            INSERT INTO meters (
                meter_number, connection_id, meter_type, manufacturer,
                installation_date, last_calibration_date, initial_reading, current_reading,
                status, fault_notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"MTR-{90000 + idx}", conn_id, meter_type,
                "PowerGrid SmartSys" if meter_type == "smart" else "VoltMeter India",
                f"{created_month}-06", (today - timedelta(days=rng.randint(30, 200))).isoformat(),
                base_reading, base_reading, meter_status, fault_notes,
            ),
        ).lastrowid

        consumers.append(
            {
                "id": cid, "user_id": uid, "name": name, "code": con_code,
                "conn_id": conn_id, "conn_num": conn_num, "meter_id": meter_id,
                "area": area, "category": cat, "tariff": tariff,
                "base_reading": base_reading, "officer_id": billing_officers[officer_idx],
            }
        )

    # Assign technicians to service areas
    for tech in technicians:
        db.execute(
            """
            INSERT INTO service_assignments (
                technician_id, service_area, assignment_type, status, assigned_by, assigned_date, notes
            ) VALUES (?, ?, 'area_coverage', 'active', ?, ?, ?)
            """,
            (tech["id"], tech["area"], admin_id, (today - timedelta(days=120)).isoformat(),
             f"Primary coverage assignment for {tech['area']}."),
        )

    # 4. Meter readings, Bills, and Payments over last 6 months
    area_to_tech = {t["area"]: t for t in technicians}
    months = [_month_offset(today, -i) for i in range(5, -1, -1)]
    unit_ranges = {
        "residential": (140, 420),
        "commercial": (380, 950),
        "industrial": (1100, 2400),
        "agricultural": (220, 560),
    }

    bill_counter = 1
    payment_counter = 1
    for c in consumers:
        prev = c["base_reading"]
        tech = area_to_tech[c["area"]]
        lo, hi = unit_ranges[c["category"]]
        for m_idx, period in enumerate(months):
            units = round(rng.uniform(lo, hi), 2)
            curr = round(prev + units, 2)
            is_latest = m_idx == len(months) - 1
            reading_date = f"{period}-20" if not is_latest else min(today.isoformat(), f"{period}-22")

            # Leave latest month readings for consumers 1, 2, 7, 8 as pending for Billing Officer demo
            reading_status = "pending" if (is_latest and c["id"] in (1, 2, 7, 8)) else "verified"
            verified_by = c["officer_id"] if reading_status == "verified" else None
            verified_at = f"{period}-21 11:30:00" if reading_status == "verified" else None

            mr_id = db.execute(
                """
                INSERT INTO meter_readings (
                    meter_id, connection_id, billing_period, reading_date,
                    previous_reading, current_reading, consumption_units,
                    recorded_by, source, status, verified_by, verified_at,
                    notes, is_faulty
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'technician', ?, ?, ?, ?, ?)
                """,
                (
                    c["meter_id"], c["conn_id"], period, reading_date,
                    prev, curr, units, tech["user_id"], reading_status,
                    verified_by, verified_at,
                    "Verified site meter capture." if reading_status == "verified" else "Awaiting billing officer verification.",
                    1 if (c["id"] == 5 and is_latest) else 0,
                ),
            ).lastrowid

            prev = curr
            db.execute("UPDATE meters SET current_reading = ?, updated_at = datetime('now') WHERE id = ?", (curr, c["meter_id"]))

            # Generate bill for all verified readings except latest for consumers 3 & 9 (ready to generate!)
            if reading_status == "verified" and not (is_latest and c["id"] in (3, 9)):
                breakdown = calculate_bill_breakdown(
                    previous_reading=curr - units,
                    current_reading=curr,
                    tariff=c["tariff"],
                    late_fee=0.0,
                )
                issue_d = date.fromisoformat(f"{period}-22") if not is_latest else today - timedelta(days=3)
                due_d = issue_d + timedelta(days=15)
                if is_latest:
                    bill_status = "paid" if c["id"] in (4, 10) else ("partial" if c["id"] == 6 else "pending")
                elif m_idx == len(months) - 2 and c["id"] in (5, 11):
                    bill_status = "overdue"
                    due_d = today - timedelta(days=12)
                    lf = round(breakdown["total_amount"] * (c["tariff"]["late_fee_percent"] / 100.0) + c["tariff"]["late_fee_fixed"], 2)
                    breakdown["late_fee"] = lf
                    breakdown["total_amount"] = round(breakdown["total_amount"] + lf, 2)
                else:
                    bill_status = "paid"

                bill_num = f"PG-BILL-{period.replace('-', '')}-{bill_counter:04d}"
                bill_counter += 1
                total_amt = breakdown["total_amount"]
                paid_amt = total_amt if bill_status == "paid" else (round(total_amt * 0.4, 2) if bill_status == "partial" else 0.0)

                bill_id = db.execute(
                    """
                    INSERT INTO bills (
                        bill_number, connection_id, consumer_id, meter_reading_id, tariff_id,
                        billing_period, issue_date, due_date, previous_reading, current_reading,
                        units_consumed, energy_charge, fixed_charge, additional_charge,
                        tax_amount, late_fee, total_amount, amount_paid, breakdown_json,
                        status, generated_by
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        bill_num, c["conn_id"], c["id"], mr_id, c["tariff"]["id"],
                        period, issue_d.isoformat(), due_d.isoformat(),
                        breakdown["previous_reading"], breakdown["current_reading"],
                        breakdown["units_consumed"], breakdown["energy_charge"],
                        breakdown["fixed_charge"], breakdown["additional_charge"],
                        breakdown["tax_amount"], breakdown["late_fee"],
                        total_amt, paid_amt, json.dumps(breakdown),
                        bill_status, c["officer_id"],
                    ),
                ).lastrowid

                if paid_amt > 0:
                    method = rng.choice(["simulated_upi", "simulated_card", "simulated_netbanking", "cash", "bank_transfer"])
                    is_offline = 1 if method in ("cash", "bank_transfer") else 0
                    pay_date = f"{period}-26 14:15:00" if not is_latest else f"{today.isoformat()} 10:30:00"
                    db.execute(
                        """
                        INSERT INTO payments (
                            receipt_number, bill_id, consumer_id, amount, payment_method,
                            transaction_ref, payment_date, status, is_offline,
                            recorded_by, verified_by, verified_at, notes
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'Paid', ?, ?, ?, ?, ?)
                        """,
                        (
                            f"PG-RCP-{period.replace('-', '')}-{payment_counter:04d}",
                            bill_id, c["id"], paid_amt, method,
                            f"PG-SEED-{payment_counter:06d}", pay_date, is_offline,
                            c["officer_id"] if is_offline else c["user_id"],
                            c["officer_id"], pay_date,
                            "Demo payment record.",
                        ),
                    )
                    payment_counter += 1

                # Add a pending offline payment awaiting verification on consumer 5 overdue bill
                if bill_status == "overdue" and c["id"] == 5:
                    db.execute(
                        """
                        INSERT INTO payments (
                            receipt_number, bill_id, consumer_id, amount, payment_method,
                            transaction_ref, payment_date, status, is_offline,
                            recorded_by, notes
                        ) VALUES (?, ?, ?, ?, 'cheque', ?, ?, 'Pending', 1, ?, ?)
                        """,
                        (
                            f"PG-RCP-{period.replace('-', '')}-{payment_counter:04d}",
                            bill_id, c["id"], round(total_amt * 0.5, 2),
                            f"PG-SEED-{payment_counter:06d}", f"{today.isoformat()} 09:45:00",
                            c["officer_id"], "Cheque received at counter; pending clearance verification.",
                        ),
                    )
                    payment_counter += 1

                # Add one failed attempt on consumer 11 overdue bill
                if bill_status == "overdue" and c["id"] == 11:
                    db.execute(
                        """
                        INSERT INTO payments (
                            receipt_number, bill_id, consumer_id, amount, payment_method,
                            transaction_ref, payment_date, status, is_offline,
                            recorded_by, notes
                        ) VALUES (?, ?, ?, ?, 'simulated_card', ?, ?, 'Failed', 0, ?, ?)
                        """,
                        (
                            f"PG-RCP-{period.replace('-', '')}-{payment_counter:04d}",
                            bill_id, c["id"], total_amt,
                            f"PG-SEED-{payment_counter:06d}", f"{today.isoformat()} 08:20:00",
                            c["user_id"], "Simulated card gateway timeout.",
                        ),
                    )
                    payment_counter += 1

    # 5. Complaints
    complaint_specs = [
        (0, "meter_fault", "high", "Digital display flickering intermittently", "The meter LCD blanks out every few minutes during peak load.", "Assigned", 1, "Technician dispatched for physical inspection."),
        (1, "voltage_issue", "medium", "Voltage fluctuation during evening hours", "Lights dim noticeably between 7 PM and 9 PM.", "In Progress", 1, "Checking transformer tap voltage in Central Zone."),
        (2, "billing", "medium", "Clarification on fuel adjustment charge", "Would like a detailed breakdown of the latest bill charges.", "Resolved", 2, "Breakdown explained and verified tariff rates."),
        (3, "power_outage", "critical", "Frequent short outages on feeder", "Two unplanned outages occurred in the morning.", "Pending", None, ""),
        (4, "meter_fault", "high", "Suspected faulty meter reading spike", "Monthly units jumped unexpectedly; requesting check.", "Assigned", 1, "Scheduled meter calibration visit."),
        (6, "connection", "low", "Load upgrade request inquiry", "Planning to add EV charger; need load upgrade inspection.", "Closed", 0, "Inspection completed; approved for 7kW upgrade."),
    ]
    for idx, (c_idx, cat, prio, subj, desc, status, t_idx, res_notes) in enumerate(complaint_specs, start=1):
        c = consumers[c_idx]
        tech_id = technicians[t_idx]["id"] if t_idx is not None else None
        resolved_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S") if status in ("Resolved", "Closed") else None
        comp_id = db.execute(
            """
            INSERT INTO complaints (
                complaint_code, consumer_id, connection_id, category, priority,
                subject, description, status, assigned_technician_id, resolution_notes, resolved_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (f"CMP-2026-{idx:03d}", c["id"], c["conn_id"], cat, prio, subj, desc, status, tech_id, res_notes, resolved_at),
        ).lastrowid

        if tech_id is not None and status in ("Assigned", "In Progress"):
            db.execute(
                """
                INSERT INTO maintenance_records (
                    request_code, technician_id, consumer_id, connection_id, meter_id, complaint_id,
                    title, description, maintenance_type, priority, status, scheduled_date,
                    visit_notes, meter_condition, created_by
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'complaint_visit', ?, ?, ?, ?, 'faulty', ?)
                """,
                (
                    f"MNT-2026-C{idx:02d}", tech_id, c["id"], c["conn_id"], c["meter_id"], comp_id,
                    subj, desc, prio, status, (today + timedelta(days=1)).isoformat(),
                    res_notes, admin_id,
                ),
            )

    # 6. Additional Maintenance Requests across all 5 statuses
    maint_specs = [
        (0, 0, "Quarterly Smart Meter Audit", "Verify seal integrity and remote sync.", "routine_inspection", "low", "Completed", (today - timedelta(days=5)).isoformat(), "All seals intact; firmware up to date.", "good"),
        (0, 3, "Commercial Feeder Check", "Thermal scan on junction box.", "line_fault", "high", "Assigned", (today + timedelta(days=2)).isoformat(), "Scheduled morning visit.", "good"),
        (1, 7, "Load Balancer Calibration", "Inspect 3-phase voltage distribution.", "routine_inspection", "medium", "In Progress", today.isoformat(), "Clamp meter readings underway.", "good"),
        (2, 5, "Industrial HT Meter Inspection", "Verify CT/PT ratio and accuracy.", "meter_repair", "high", "Assigned", (today + timedelta(days=3)).isoformat(), "Bring calibrated reference kit.", "good"),
        (2, 11, "Rural Feeder Meter Reading Visit", "Capture monthly irrigation meter value.", "reading_visit", "low", "Completed", (today - timedelta(days=8)).isoformat(), "Reading captured and logged.", "good"),
        (1, 4, "Replace Flickering Meter Unit", "Replace faulty meter MTR-90005.", "meter_replacement", "high", "Pending", (today + timedelta(days=4)).isoformat(), "Awaiting replacement hardware dispatch.", "faulty"),
        (0, 9, "Rescheduled Panel Inspection", "Consumer site was locked during first visit.", "routine_inspection", "medium", "Rejected", (today - timedelta(days=3)).isoformat(), "Site inaccessible; coordinate new slot.", "good"),
    ]
    for idx, (t_idx, c_idx, title, desc, mtype, prio, status, sched, notes, cond) in enumerate(maint_specs, start=1):
        tech = technicians[t_idx]
        c = consumers[c_idx]
        comp_date = sched if status == "Completed" else None
        db.execute(
            """
            INSERT INTO maintenance_records (
                request_code, technician_id, consumer_id, connection_id, meter_id,
                title, description, maintenance_type, priority, status,
                scheduled_date, completed_date, visit_notes, inspection_details,
                meter_condition, created_by
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"MNT-2026-{idx:03d}", tech["id"], c["id"], c["conn_id"], c["meter_id"],
                title, desc, mtype, prio, status, sched, comp_date, notes,
                "Voltage within +/-2% nominal range." if status == "Completed" else "",
                cond, admin_id,
            ),
        )

    # 7. Notifications
    db.execute(
        "INSERT INTO notifications (user_id, title, message, category, link_url) VALUES (?, ?, ?, 'system', '/admin/complaints')",
        (admin_id, "Welcome to PowerGrid", "Sample dataset initialized with 12 consumers, 3 technicians, and 2 billing officers."),
    )
    for bo_id in billing_officers:
        db.execute(
            "INSERT INTO notifications (user_id, title, message, category, link_url) VALUES (?, ?, ?, 'reading', '/billing/readings')",
            (bo_id, "Pending Meter Readings", "New meter readings are awaiting your verification before bill generation."),
        )
    for tech in technicians:
        db.execute(
            "INSERT INTO notifications (user_id, title, message, category, link_url) VALUES (?, ?, ?, 'maintenance', '/technician/tasks')",
            (tech["user_id"], "Active Maintenance Assignments", f"You have maintenance tasks assigned in {tech['area']}."),
        )
    for c in consumers[:6]:
        db.execute(
            "INSERT INTO notifications (user_id, title, message, category, link_url) VALUES (?, ?, ?, 'bill', '/consumer/bills')",
            (c["user_id"], "Latest Bill Available", "Your latest electricity statement is ready to view and download as PDF."),
        )

    db.commit()
    return {
        "skipped": False,
        "users": 1 + len(billing_officers) + len(technicians) + len(consumers),
        "consumers": len(consumers),
        "technicians": len(technicians),
        "billing_officers": len(billing_officers),
        "tariffs": len(tariff_specs),
    }
