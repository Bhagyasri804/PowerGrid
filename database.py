"""SQLite connection management, initialization, and safe migrations."""

import sqlite3
from pathlib import Path
from types import SimpleNamespace
from flask import current_app, g

from models.schema import MIGRATIONS, SCHEMA_SQL


def _connect(db_path: str) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def get_db() -> sqlite3.Connection:
    """Return a request-scoped SQLite connection with foreign keys enabled."""
    if "db" not in g:
        g.db = _connect(current_app.config["DATABASE_PATH"])
    return g.db


def close_db(e=None) -> None:
    """Close the request-scoped SQLite connection if open."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def _apply_safe_migrations(conn: sqlite3.Connection) -> None:
    """Safely add missing columns without deleting or modifying existing data."""
    for table, column, definition in MIGRATIONS:
        existing_cols = {
            row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        if existing_cols and column not in existing_cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_db(db_path: str | None = None) -> None:
    """Initialize schema safely without deleting existing data."""
    target_path = db_path or current_app.config["DATABASE_PATH"]
    conn = _connect(target_path)
    try:
        conn.executescript(SCHEMA_SQL)
        _apply_safe_migrations(conn)
        conn.commit()
    finally:
        conn.close()


def init_app(app) -> None:
    """Register database teardown hook with the Flask app."""
    app.teardown_appcontext(close_db)


def query_all(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    return get_db().execute(sql, params).fetchall()


def query_one(sql: str, params: tuple = ()):
    return get_db().execute(sql, params).fetchone()


def execute_db(sql: str, params: tuple = ()) -> int:
    db = get_db()
    cur = db.execute(sql, params)
    db.commit()
    return cur.lastrowid


def paginate_query(
    select_sql: str,
    count_sql: str,
    params: tuple = (),
    page: int = 1,
    per_page: int = 10,
):
    """Run a parameterized query with pagination metadata."""
    page = max(1, int(page or 1))
    per_page = max(1, min(100, int(per_page or 10)))
    total = get_db().execute(count_sql, params).fetchone()[0]
    pages = max(1, (total + per_page - 1) // per_page)
    if page > pages:
        page = pages
    offset = (page - 1) * per_page
    items = get_db().execute(
        f"{select_sql} LIMIT ? OFFSET ?", (*params, per_page, offset)
    ).fetchall()
    return SimpleNamespace(
        items=items,
        page=page,
        per_page=per_page,
        total=total,
        pages=pages,
        has_prev=page > 1,
        has_next=page < pages,
    )
