"""Explicit report inventory, extended as individual dashboards are added."""

from services.insights.zone_inventory import REPORT as ZONE_INVENTORY

REPORTS = {
    ZONE_INVENTORY.slug: ZONE_INVENTORY,}


def available_reports(role):
    return sorted(
        (report for report in REPORTS.values() if role in report.roles),
        key=lambda report: (report.group, report.title),
    )
