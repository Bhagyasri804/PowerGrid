"""PowerGrid – Smart Electricity Management System Flask Application Factory."""

import click
from dotenv import load_dotenv
from flask import Flask, render_template

from config import CONFIG_MAP
from database import init_app as init_db_app, init_db
from routes.admin import admin_bp
from routes.insights import insights_bp
from routes.auth import auth_bp
from routes.billing import billing_bp
from routes.consumer import consumer_bp
from routes.technician import technician_bp
from services.auth_service import (
    ROLE_LABELS,
    dashboard_url_for,
    get_csrf_token,
    get_current_user,
    validate_csrf,
)
from services.notification_service import get_unread_count, get_user_notifications
from services.seed_service import seed_sample_data

load_dotenv()


def create_app(config_name: str = "development", config_overrides: dict | None = None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    cfg = CONFIG_MAP.get(config_name, CONFIG_MAP["development"])
    app.config.from_object(cfg)
    if config_overrides:
        app.config.update(config_overrides)

    # Register DB lifecycle and ensure schema exists safely (never wipes existing data).
    init_db_app(app)
    init_db(app.config["DATABASE_PATH"])

    # CSRF protection for all state-changing requests.
    @app.before_request
    def _csrf_guard():
        validate_csrf()

    # Register blueprints.
    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(technician_bp)
    app.register_blueprint(consumer_bp)
    app.register_blueprint(billing_bp)
    app.register_blueprint(insights_bp)

    # Template helpers and context globals.
    @app.context_processor
    def _inject_globals():
        user = get_current_user()
        unread = get_unread_count(user["id"]) if user else 0
        nav_notifications = get_user_notifications(user["id"], limit=5) if user else []
        return {
            "app_name": app.config["APP_NAME"],
            "app_tagline": app.config["APP_TAGLINE"],
            "currency": app.config["CURRENCY_SYMBOL"],
            "current_user": user,
            "role_labels": ROLE_LABELS,
            "csrf_token": get_csrf_token,
            "dashboard_url_for": dashboard_url_for,
            "unread_notifications_count": unread,
            "nav_notifications": nav_notifications,
        }

    @app.template_filter("money")
    def _money_filter(value):
        try:
            num = float(value or 0)
        except (TypeError, ValueError):
            num = 0.0
        return f"{app.config['CURRENCY_SYMBOL']}{num:,.2f}"

    @app.template_filter("status_badge")
    def _status_badge_filter(status):
        key = str(status or "").strip().lower()
        mapping = {
            "active": "success",
            "paid": "success",
            "completed": "success",
            "resolved": "success",
            "verified": "success",
            "good": "success",
            "pending": "warning",
            "partial": "info",
            "assigned": "primary",
            "in progress": "info",
            "closed": "secondary",
            "inactive": "secondary",
            "replaced": "secondary",
            "overdue": "danger",
            "failed": "danger",
            "rejected": "danger",
            "faulty": "danger",
            "damaged": "danger",
            "suspended": "danger",
            "disconnected": "danger",
            "cancelled": "dark",
            "critical": "danger",
            "high": "warning",
            "medium": "info",
            "low": "secondary",
        }
        return mapping.get(key, "secondary")

    # Error handlers.
    @app.errorhandler(403)
    def _forbidden(error):
        return render_template("errors/403.html", description=getattr(error, "description", "Access denied.")), 403

    @app.errorhandler(404)
    def _not_found(error):
        return render_template("errors/404.html", description=getattr(error, "description", "Page not found.")), 404

    @app.errorhandler(500)
    def _server_error(error):
        return render_template("errors/500.html"), 500

    # CLI commands (explicit DB init & sample data seeding).
    @app.cli.command("init-db")
    def _cli_init_db():
        """Initialize SQLite schema safely without deleting existing data."""
        init_db(app.config["DATABASE_PATH"])
        click.echo(f"PowerGrid database initialized at {app.config['DATABASE_PATH']}")

    @app.cli.command("seed-db")
    @click.option("--force", is_flag=True, help="Proceed even if users already exist (use carefully).")
    def _cli_seed_db(force):
        """Insert sample demo records into the database (explicit command only)."""
        init_db(app.config["DATABASE_PATH"])
        with app.app_context():
            result = seed_sample_data(force=force)
        if result.get("skipped"):
            click.echo(f"Skipped: {result['reason']}")
        else:
            click.echo(
                f"Seeded PowerGrid successfully: {result['users']} users "
                f"(1 admin, {result['billing_officers']} billing officers, "
                f"{result['technicians']} technicians, {result['consumers']} consumers, "
                f"{result['tariffs']} tariffs)."
            )

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
