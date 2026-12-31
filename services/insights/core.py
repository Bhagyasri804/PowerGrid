"""Shared reporting primitives; SQL is defined by trusted report modules only."""
from dataclasses import dataclass
import csv
import io
import sqlite3


@dataclass(frozen=True)
class Report:
    slug: str
    title: str
    description: str
    roles: tuple[str, ...]
    columns: tuple[str, ...]
    sql: str
    group: str = "Operations"


def _parameters(report, role, user_id, search):
    if role not in report.roles:
        raise PermissionError("Report is not available for this role")
    if not isinstance(user_id, int) or user_id <= 0:
        raise ValueError("An authenticated user ID is required")
    return {
        "role": role,
        "uid": user_id,
        "search": str(search or "").strip()[:100],
    }


def _filtered_sql(report):
    # All report queries alias their first, searchable column as label.
    return (
        f"WITH report_rows AS ({report.sql}) "
        "SELECT * FROM report_rows "
        "WHERE instr(lower(CAST(label AS TEXT)), lower(:search)) > 0 "
        "OR :search = ''"
    )


def fetch_page(conn, report, role, user_id, search="", page=1, per_page=25):
    """Apply literal search, deterministic ordering and bounded pagination."""
    params = _parameters(report, role, user_id, search)
    page = max(1, int(page))
    per_page = max(1, min(100, int(per_page)))
    base = _filtered_sql(report)
    total = conn.execute(f"SELECT COUNT(*) FROM ({base})", params).fetchone()[0]
    pages = max(1, (total + per_page - 1) // per_page)
    page = min(page, pages)
    rows = conn.execute(
        base + " ORDER BY label COLLATE NOCASE, 2 LIMIT :limit OFFSET :offset",
        {**params, "limit": per_page, "offset": (page - 1) * per_page},
    ).fetchall()
    return {
        "rows": [tuple(row) for row in rows],
        "total": total,
        "page": page,
        "pages": pages,
        "per_page": per_page,
    }


def csv_cell(value):
    """Neutralize spreadsheet formulas without changing numeric values."""
    if value is None:
        return ""
    if isinstance(value, str) and (
        value.startswith(("\t", "\r", "\n"))
        or value.lstrip().startswith(("=", "+", "-", "@"))
    ):
        return "'" + value
    return value


def export_csv(conn, report, role, user_id, search="", limit=10000):
    params = _parameters(report, role, user_id, search)
    cap = max(1, min(10000, int(limit)))
    rows = conn.execute(
        _filtered_sql(report) + " ORDER BY label COLLATE NOCASE, 2 LIMIT :limit",
        {**params, "limit": cap + 1},
    ).fetchall()
    if len(rows) > cap:
        raise OverflowError("Too many results; narrow the search before exporting.")
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(report.columns)
    writer.writerows(tuple(csv_cell(value) for value in row) for row in rows)
    return out.getvalue()
