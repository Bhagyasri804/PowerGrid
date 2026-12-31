"""Explicit report inventory, extended as individual dashboards are added."""

REPORTS = {}


def available_reports(role):
    return sorted(
        (report for report in REPORTS.values() if role in report.roles),
        key=lambda report: (report.group, report.title),
    )
