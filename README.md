# PowerGrid – Smart Electricity Management System

**PowerGrid** is a full-stack Python Flask + SQLite web application featuring **four independent, role-based dashboards** for **Administrators**, **Technicians**, **Consumers**, and **Billing Officers**.

Every dashboard, form, table, filter, PDF export, CSV export, and Chart.js visualization is backed by real parameterized SQLite queries and strict server-side role and record-ownership authorization.

---

## Main Objectives

- Centralize electricity consumers, technicians, connections, meters, and configurable slab-based tariffs.
- Streamline the complete operational workflow from meter reading capture to reading verification, bill generation, payment collection, and reporting.
- Enforce strong authentication, CSRF protection, salted password hashing, and isolated backend authorization for every role.
- Provide actionable analytics using real database records with responsive Chart.js dashboards.

---

## Technology Stack

- **Backend:** Python 3, Flask, Werkzeug password hashing, Flask sessions, ReportLab (PDF bills)
- **Database:** SQLite 3 (foreign-key enforcement, WAL mode, safe additive migrations, indexes)
- **Frontend:** HTML5, CSS3, JavaScript, Bootstrap 5, Bootstrap Icons, Chart.js, Jinja2

No React, Angular, Vue, Node.js, MongoDB, paid APIs, or external database servers are used.

---

## Four Independent Dashboards

### 1. Admin Dashboard (`/admin/dashboard`)
- Live overview KPIs: consumers, technicians, connections, generated bills, revenue collected, pending complaints, pending maintenance, and monthly consumption.
- Consumer management: add, edit, delete (with confirmation dialog), search, filter by category/status, and individual profile with usage chart.
- Technician management: register, edit, activate/deactivate, assign service areas, and track assignments.
- Electricity management: connections, meters, configurable tariff slabs/fixed charges/taxes/late fees, and meter reading history.
- Billing & complaints monitoring: view all bills, payment summaries, manage complaints, assign technicians, schedule maintenance.
- Reports: monthly consumption, monthly revenue, consumer growth, technician performance, and complaint status breakdown.

### 2. Technician Dashboard (`/technician/dashboard`)
- Technician profile and assigned service areas.
- Overview of assigned, pending, in-progress, completed, and rejected maintenance tasks.
- Authorized consumer and connection details scoped strictly to assigned zones/tasks.
- Record current meter readings with live previous-reading validation.
- Report faulty or damaged meters (notifies admins automatically).
- Update maintenance task status (`Pending`, `Assigned`, `In Progress`, `Completed`, `Rejected`), visit notes, inspection details, and meter condition.
- Maintenance activity report with CSV export and print view.

### 3. Consumer Dashboard (`/consumer/dashboard`)
- Personal profile and address updates.
- Electricity connection details, meter info, and assigned tariff slab schedule.
- Current and previous electricity bills with complete slab calculation breakdowns.
- Monthly electricity consumption analytics and Chart.js visualizations.
- **Simulated online bill payment** (UPI / Card / Net Banking — demo only, no real credentials or gateway).
- Download electricity bills as formatted **PDF** documents.
- Payment history, meter reading history, complaint submission/tracking, and notifications.

### 4. Billing Officer Dashboard (`/billing/dashboard`)
- Billing overview strictly scoped to assigned consumer accounts.
- Verify or reject technician-submitted meter readings.
- Live slab-based bill preview and generation from verified readings (with duplicate prevention).
- Track pending, partial, and overdue bills with automatic configurable late fee calculation.
- Record offline payments (cash, cheque, bank transfer) and verify pending payments.
- Monthly billing statements, collection analytics charts, PDF bill export, and **CSV export**.

---

## Project Structure

```text
PowerGrid/
├── app.py                     # App factory, CLI commands, CSRF guard, error handlers
├── config.py                  # Configuration classes
├── database.py                # SQLite connection, schema init, safe migrations, pagination
├── requirements.txt           # Python dependencies
├── README.md                  # Documentation and Windows PowerShell instructions
├── instance/                  # SQLite database directory (created at runtime)
├── models/
│   └── schema.py              # 13 relational SQLite tables, constraints, indexes
├── routes/
│   ├── auth.py                # Login, logout, profile, password, notifications
│   ├── admin.py               # Admin dashboard, CRUD, monitoring, reports
│   ├── technician.py          # Technician dashboard, tasks, readings, faults, report
│   ├── consumer.py            # Consumer dashboard, bills, PDF, simulated pay, complaints
│   └── billing.py             # Billing officer dashboard, verification, bills, CSV, payments
├── services/
│   ├── auth_service.py        # CSRF, password validation, RBAC decorators
│   ├── billing_service.py     # Slab calculations, late fees, bill gen, payments
│   ├── analytics_service.py   # Chart.js datasets, KPIs, admin reports
│   ├── notification_service.py# User notification helpers
│   ├── pdf_service.py         # ReportLab PDF bill generator
│   └── seed_service.py        # Explicit sample-data initializer
├── templates/
│   ├── base.html
│   ├── macros.html
│   ├── auth/
│   ├── admin/
│   ├── technician/
│   ├── consumer/
│   ├── billing/
│   └── errors/
├── static/
│   ├── css/style.css
│   ├── js/main.js
│   ├── js/charts.js
│   └── images/logo.svg
└── tests/
    ├── test_base.py
    ├── test_auth_and_rbac.py
    ├── test_admin_crud.py
    ├── test_billing_and_readings.py
    └── test_workflows_and_exports.py
```

---

## Database Tables (13)

`users`, `consumers`, `technicians`, `tariffs`, `connections`, `meters`, `meter_readings`, `service_assignments`, `bills`, `payments`, `complaints`, `maintenance_records`, `notifications`.

---

## Windows PowerShell Setup & Run Instructions

### 1. Open the repository folder
```powershell
Set-Location C:\Projects\PowerGrid
```

### 2. Create and activate a virtual environment
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

### 3. Install dependencies
```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 4. Initialize the SQLite database
```powershell
flask --app app init-db
```

### 5. Load sample data (explicit command only)
> Sample records are **never** inserted automatically during startup.
```powershell
flask --app app seed-db
```

### 6. Start the application
```powershell
flask --app app run --debug
```
Open your browser at: `http://127.0.0.1:5000`

---

## Sample Login Credentials

> **Security Notice:** Change these default passwords immediately via **Change Password** after exploring the application or before sharing any deployment.

| Role | Username | Password | Scope |
|------|----------|----------|-------|
| **Admin** | `admin` | `Admin@123` | Full system access |
| **Billing Officer 1** | `billing1` | `Billing@123` | Consumers CON-1001 to CON-1006 |
| **Billing Officer 2** | `billing2` | `Billing@123` | Consumers CON-1007 to CON-1012 |
| **Technician 1** | `tech1` | `Tech@123` | North Zone |
| **Technician 2** | `tech2` | `Tech@123` | Central Zone |
| **Technician 3** | `tech3` | `Tech@123` | South Zone |
| **Consumers (12)** | `consumer1` … `consumer12` | `Consumer@123` | Own records only |

---

## Running Automated Tests

All tests use an isolated temporary SQLite database and do not modify `instance/powergrid.db`.

```powershell
python -m unittest discover -s tests -v
```

### Syntax Compilation Check
```powershell
python -m compileall -q app.py config.py database.py models routes services tests
```

## Operations Insights

Open **Operations Insights** in the sidebar after signing in. The workspace
contains 29 read-only dashboards for grid assets, billing intelligence, meter
intelligence, service operations and field operations. Reports expose only
roles and records permitted by the current authenticated account.

Each report includes literal text search, pagination, an empty state and
CSV export with spreadsheet-formula protection. CSV exports are limited to
10,000 matching rows; narrow the search before exporting larger datasets.
The dashboards use the existing database and do not change billing or meter
records. Refer to `docs/insights/` for the individual report descriptions.

Run the new test suite with:
```powershell
python -m unittest discover -s tests -p "test_insights*.py" -v
```
