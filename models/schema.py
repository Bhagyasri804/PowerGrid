"""SQLite relational schema and safe migration definitions for PowerGrid."""

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    full_name TEXT NOT NULL,
    phone TEXT DEFAULT '',
    role TEXT NOT NULL CHECK (role IN ('admin', 'technician', 'consumer', 'billing_officer')),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    last_login_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS consumers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL UNIQUE,
    consumer_code TEXT NOT NULL UNIQUE,
    address TEXT NOT NULL,
    city TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT '',
    postal_code TEXT NOT NULL DEFAULT '',
    service_area TEXT NOT NULL DEFAULT 'Central Zone',
    id_proof_number TEXT DEFAULT '',
    connection_category TEXT NOT NULL DEFAULT 'residential'
        CHECK (connection_category IN ('residential', 'commercial', 'industrial', 'agricultural')),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'inactive', 'suspended')),
    assigned_billing_officer_id INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (assigned_billing_officer_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS technicians (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL UNIQUE,
    employee_code TEXT NOT NULL UNIQUE,
    specialization TEXT NOT NULL DEFAULT 'General Maintenance',
    service_area TEXT NOT NULL DEFAULT 'Central Zone',
    phone TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'inactive')),
    hired_date TEXT NOT NULL DEFAULT (date('now')),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS tariffs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    connection_type TEXT NOT NULL
        CHECK (connection_type IN ('residential', 'commercial', 'industrial', 'agricultural')),
    slabs_json TEXT NOT NULL,
    fixed_charge REAL NOT NULL DEFAULT 0 CHECK (fixed_charge >= 0),
    additional_charge_label TEXT NOT NULL DEFAULT 'Service & Fuel Adjustment',
    additional_charge_amount REAL NOT NULL DEFAULT 0 CHECK (additional_charge_amount >= 0),
    tax_percent REAL NOT NULL DEFAULT 5.0 CHECK (tax_percent >= 0 AND tax_percent <= 100),
    late_fee_percent REAL NOT NULL DEFAULT 2.0 CHECK (late_fee_percent >= 0 AND late_fee_percent <= 100),
    late_fee_fixed REAL NOT NULL DEFAULT 0 CHECK (late_fee_fixed >= 0),
    grace_days INTEGER NOT NULL DEFAULT 5 CHECK (grace_days >= 0),
    effective_from TEXT NOT NULL DEFAULT (date('now')),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    description TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS connections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    connection_number TEXT NOT NULL UNIQUE,
    consumer_id INTEGER NOT NULL,
    tariff_id INTEGER NOT NULL,
    connection_type TEXT NOT NULL
        CHECK (connection_type IN ('residential', 'commercial', 'industrial', 'agricultural')),
    sanctioned_load_kw REAL NOT NULL DEFAULT 5.0 CHECK (sanctioned_load_kw > 0),
    supply_voltage TEXT NOT NULL DEFAULT '230V Single Phase',
    service_address TEXT NOT NULL,
    service_area TEXT NOT NULL DEFAULT 'Central Zone',
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'disconnected', 'pending', 'suspended')),
    installed_date TEXT NOT NULL DEFAULT (date('now')),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (consumer_id) REFERENCES consumers (id) ON DELETE CASCADE,
    FOREIGN KEY (tariff_id) REFERENCES tariffs (id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS meters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meter_number TEXT NOT NULL UNIQUE,
    connection_id INTEGER NOT NULL UNIQUE,
    meter_type TEXT NOT NULL DEFAULT 'smart'
        CHECK (meter_type IN ('smart', 'digital', 'analog')),
    manufacturer TEXT DEFAULT 'PowerGrid Metering',
    installation_date TEXT NOT NULL DEFAULT (date('now')),
    last_calibration_date TEXT,
    initial_reading REAL NOT NULL DEFAULT 0 CHECK (initial_reading >= 0),
    current_reading REAL NOT NULL DEFAULT 0 CHECK (current_reading >= 0),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'faulty', 'damaged', 'replaced', 'inactive')),
    fault_notes TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (connection_id) REFERENCES connections (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS meter_readings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meter_id INTEGER NOT NULL,
    connection_id INTEGER NOT NULL,
    billing_period TEXT NOT NULL,
    reading_date TEXT NOT NULL,
    previous_reading REAL NOT NULL CHECK (previous_reading >= 0),
    current_reading REAL NOT NULL CHECK (current_reading >= previous_reading),
    consumption_units REAL NOT NULL CHECK (consumption_units >= 0),
    recorded_by INTEGER,
    source TEXT NOT NULL DEFAULT 'technician'
        CHECK (source IN ('technician', 'admin', 'billing_officer')),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'verified', 'rejected')),
    verified_by INTEGER,
    verified_at TEXT,
    notes TEXT DEFAULT '',
    is_faulty INTEGER NOT NULL DEFAULT 0 CHECK (is_faulty IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (meter_id) REFERENCES meters (id) ON DELETE CASCADE,
    FOREIGN KEY (connection_id) REFERENCES connections (id) ON DELETE CASCADE,
    FOREIGN KEY (recorded_by) REFERENCES users (id) ON DELETE SET NULL,
    FOREIGN KEY (verified_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS service_assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    technician_id INTEGER NOT NULL,
    service_area TEXT NOT NULL,
    consumer_id INTEGER,
    connection_id INTEGER,
    assignment_type TEXT NOT NULL DEFAULT 'area_coverage'
        CHECK (assignment_type IN ('area_coverage', 'inspection', 'meter_reading', 'maintenance', 'complaint')),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'completed', 'cancelled')),
    assigned_by INTEGER,
    assigned_date TEXT NOT NULL DEFAULT (date('now')),
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (technician_id) REFERENCES technicians (id) ON DELETE CASCADE,
    FOREIGN KEY (consumer_id) REFERENCES consumers (id) ON DELETE SET NULL,
    FOREIGN KEY (connection_id) REFERENCES connections (id) ON DELETE SET NULL,
    FOREIGN KEY (assigned_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS bills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bill_number TEXT NOT NULL UNIQUE,
    connection_id INTEGER NOT NULL,
    consumer_id INTEGER NOT NULL,
    meter_reading_id INTEGER NOT NULL,
    tariff_id INTEGER NOT NULL,
    billing_period TEXT NOT NULL,
    issue_date TEXT NOT NULL,
    due_date TEXT NOT NULL,
    previous_reading REAL NOT NULL CHECK (previous_reading >= 0),
    current_reading REAL NOT NULL CHECK (current_reading >= previous_reading),
    units_consumed REAL NOT NULL CHECK (units_consumed >= 0),
    energy_charge REAL NOT NULL CHECK (energy_charge >= 0),
    fixed_charge REAL NOT NULL DEFAULT 0 CHECK (fixed_charge >= 0),
    additional_charge REAL NOT NULL DEFAULT 0 CHECK (additional_charge >= 0),
    tax_amount REAL NOT NULL DEFAULT 0 CHECK (tax_amount >= 0),
    late_fee REAL NOT NULL DEFAULT 0 CHECK (late_fee >= 0),
    total_amount REAL NOT NULL CHECK (total_amount >= 0),
    amount_paid REAL NOT NULL DEFAULT 0 CHECK (amount_paid >= 0),
    breakdown_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'paid', 'overdue', 'partial', 'cancelled')),
    generated_by INTEGER,
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (connection_id, billing_period),
    FOREIGN KEY (connection_id) REFERENCES connections (id) ON DELETE CASCADE,
    FOREIGN KEY (consumer_id) REFERENCES consumers (id) ON DELETE CASCADE,
    FOREIGN KEY (meter_reading_id) REFERENCES meter_readings (id) ON DELETE RESTRICT,
    FOREIGN KEY (tariff_id) REFERENCES tariffs (id) ON DELETE RESTRICT,
    FOREIGN KEY (generated_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    receipt_number TEXT NOT NULL UNIQUE,
    bill_id INTEGER NOT NULL,
    consumer_id INTEGER NOT NULL,
    amount REAL NOT NULL CHECK (amount > 0),
    payment_method TEXT NOT NULL
        CHECK (payment_method IN ('simulated_card', 'simulated_upi', 'simulated_netbanking', 'cash', 'cheque', 'bank_transfer')),
    transaction_ref TEXT NOT NULL UNIQUE,
    payment_date TEXT NOT NULL DEFAULT (datetime('now')),
    status TEXT NOT NULL DEFAULT 'Pending'
        CHECK (status IN ('Pending', 'Paid', 'Failed')),
    is_offline INTEGER NOT NULL DEFAULT 0 CHECK (is_offline IN (0, 1)),
    recorded_by INTEGER,
    verified_by INTEGER,
    verified_at TEXT,
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (bill_id) REFERENCES bills (id) ON DELETE CASCADE,
    FOREIGN KEY (consumer_id) REFERENCES consumers (id) ON DELETE CASCADE,
    FOREIGN KEY (recorded_by) REFERENCES users (id) ON DELETE SET NULL,
    FOREIGN KEY (verified_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS complaints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    complaint_code TEXT NOT NULL UNIQUE,
    consumer_id INTEGER NOT NULL,
    connection_id INTEGER,
    category TEXT NOT NULL DEFAULT 'billing'
        CHECK (category IN ('billing', 'meter_fault', 'power_outage', 'voltage_issue', 'connection', 'other')),
    priority TEXT NOT NULL DEFAULT 'medium'
        CHECK (priority IN ('low', 'medium', 'high', 'critical')),
    subject TEXT NOT NULL,
    description TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Pending'
        CHECK (status IN ('Pending', 'Assigned', 'In Progress', 'Resolved', 'Closed', 'Rejected')),
    assigned_technician_id INTEGER,
    resolution_notes TEXT DEFAULT '',
    resolved_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (consumer_id) REFERENCES consumers (id) ON DELETE CASCADE,
    FOREIGN KEY (connection_id) REFERENCES connections (id) ON DELETE SET NULL,
    FOREIGN KEY (assigned_technician_id) REFERENCES technicians (id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS maintenance_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_code TEXT NOT NULL UNIQUE,
    technician_id INTEGER,
    consumer_id INTEGER,
    connection_id INTEGER,
    meter_id INTEGER,
    complaint_id INTEGER,
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    maintenance_type TEXT NOT NULL DEFAULT 'routine_inspection'
        CHECK (maintenance_type IN ('routine_inspection', 'meter_replacement', 'meter_repair', 'line_fault', 'reading_visit', 'complaint_visit')),
    priority TEXT NOT NULL DEFAULT 'medium'
        CHECK (priority IN ('low', 'medium', 'high', 'critical')),
    status TEXT NOT NULL DEFAULT 'Pending'
        CHECK (status IN ('Pending', 'Assigned', 'In Progress', 'Completed', 'Rejected')),
    scheduled_date TEXT,
    completed_date TEXT,
    visit_notes TEXT DEFAULT '',
    inspection_details TEXT DEFAULT '',
    meter_condition TEXT DEFAULT 'good'
        CHECK (meter_condition IN ('good', 'faulty', 'damaged', 'replaced')),
    created_by INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (technician_id) REFERENCES technicians (id) ON DELETE SET NULL,
    FOREIGN KEY (consumer_id) REFERENCES consumers (id) ON DELETE SET NULL,
    FOREIGN KEY (connection_id) REFERENCES connections (id) ON DELETE SET NULL,
    FOREIGN KEY (meter_id) REFERENCES meters (id) ON DELETE SET NULL,
    FOREIGN KEY (complaint_id) REFERENCES complaints (id) ON DELETE SET NULL,
    FOREIGN KEY (created_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'system'
        CHECK (category IN ('bill', 'payment', 'complaint', 'maintenance', 'reading', 'system')),
    link_url TEXT DEFAULT '',
    is_read INTEGER NOT NULL DEFAULT 0 CHECK (is_read IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

-- Indexes for fast searching, filtering, and analytics
CREATE INDEX IF NOT EXISTS idx_users_role ON users (role);
CREATE INDEX IF NOT EXISTS idx_consumers_status ON consumers (status);
CREATE INDEX IF NOT EXISTS idx_consumers_category ON consumers (connection_category);
CREATE INDEX IF NOT EXISTS idx_consumers_area ON consumers (service_area);
CREATE INDEX IF NOT EXISTS idx_consumers_billing_officer ON consumers (assigned_billing_officer_id);
CREATE INDEX IF NOT EXISTS idx_technicians_area ON technicians (service_area);
CREATE INDEX IF NOT EXISTS idx_technicians_status ON technicians (status);
CREATE INDEX IF NOT EXISTS idx_connections_consumer ON connections (consumer_id);
CREATE INDEX IF NOT EXISTS idx_connections_status ON connections (status);
CREATE INDEX IF NOT EXISTS idx_connections_type ON connections (connection_type);
CREATE INDEX IF NOT EXISTS idx_meters_status ON meters (status);
CREATE INDEX IF NOT EXISTS idx_readings_connection_period ON meter_readings (connection_id, billing_period);
CREATE INDEX IF NOT EXISTS idx_readings_status ON meter_readings (status);
CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_verified_reading
    ON meter_readings (connection_id, billing_period)
    WHERE status = 'verified';
CREATE INDEX IF NOT EXISTS idx_assignments_tech ON service_assignments (technician_id);
CREATE INDEX IF NOT EXISTS idx_assignments_area ON service_assignments (service_area);
CREATE INDEX IF NOT EXISTS idx_bills_consumer ON bills (consumer_id);
CREATE INDEX IF NOT EXISTS idx_bills_period ON bills (billing_period);
CREATE INDEX IF NOT EXISTS idx_bills_status ON bills (status);
CREATE INDEX IF NOT EXISTS idx_payments_bill ON payments (bill_id);
CREATE INDEX IF NOT EXISTS idx_payments_consumer ON payments (consumer_id);
CREATE INDEX IF NOT EXISTS idx_payments_status ON payments (status);
CREATE INDEX IF NOT EXISTS idx_complaints_consumer ON complaints (consumer_id);
CREATE INDEX IF NOT EXISTS idx_complaints_status ON complaints (status);
CREATE INDEX IF NOT EXISTS idx_complaints_tech ON complaints (assigned_technician_id);
CREATE INDEX IF NOT EXISTS idx_maintenance_tech ON maintenance_records (technician_id);
CREATE INDEX IF NOT EXISTS idx_maintenance_status ON maintenance_records (status);
CREATE INDEX IF NOT EXISTS idx_notifications_user_read ON notifications (user_id, is_read);
"""

# Safe additive column migrations for existing databases.
MIGRATIONS = [
    ("consumers", "assigned_billing_officer_id", "INTEGER"),
    ("meters", "fault_notes", "TEXT DEFAULT ''"),
    ("meter_readings", "is_faulty", "INTEGER NOT NULL DEFAULT 0"),
    ("bills", "notes", "TEXT DEFAULT ''"),
    ("maintenance_records", "meter_condition", "TEXT DEFAULT 'good'"),
]
