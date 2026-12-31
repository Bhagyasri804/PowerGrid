"""Authenticated, read-only analytics dashboard routes."""
from flask import Blueprint, Response, abort, render_template, request

from database import get_db
from services.auth_service import get_current_user, login_required
from services.insights.catalog import REPORTS, available_reports
from services.insights.core import export_csv, fetch_page

insights_bp = Blueprint("insights", __name__, url_prefix="/insights")


@insights_bp.get("/")
@login_required
def index():
    user = get_current_user()
    return render_template(
        "insights/index.html", reports=available_reports(user["role"])
    )


def _authorized_report(slug):
    report = REPORTS.get(slug)
    if report is None:
        abort(404)
    user = get_current_user()
    if user["role"] not in report.roles:
        abort(403)
    return report, user


@insights_bp.get("/<slug>")
@login_required
def detail(slug):
    report, user = _authorized_report(slug)
    search = request.args.get("q", "")[:100]
    page = request.args.get("page", 1, type=int)
    data = fetch_page(get_db(), report, user["role"], user["id"], search, page)
    return render_template("insights/detail.html", report=report, data=data, search=search)


@insights_bp.get("/<slug>/export")
@login_required
def export(slug):
    report, user = _authorized_report(slug)
    try:
        result = export_csv(
            get_db(), report, user["role"], user["id"], request.args.get("q", "")[:100]
        )
    except OverflowError as error:
        return Response(str(error), status=400, mimetype="text/plain")
    response = Response(result, mimetype="text/csv")
    response.headers["Content-Disposition"] = f'attachment; filename="{report.slug}.csv"'
    response.headers["Cache-Control"] = "private, no-store"
    return response
