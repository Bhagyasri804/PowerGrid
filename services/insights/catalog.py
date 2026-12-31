"""Explicit report inventory, extended as individual dashboards are added."""

from services.insights.zone_inventory import REPORT as ZONE_INVENTORY

from services.insights.connection_load import REPORT as CONNECTION_LOAD

from services.insights.meter_inventory import REPORT as METER_INVENTORY

from services.insights.calibration_register import REPORT as CALIBRATION_REGISTER

from services.insights.load_by_category import REPORT as LOAD_BY_CATEGORY

from services.insights.tariff_registry import REPORT as TARIFF_REGISTRY

from services.insights.unmetered_connections import REPORT as UNMETERED_CONNECTIONS

from services.insights.consumer_directory_health import REPORT as CONSUMER_DIRECTORY_HEALTH

from services.insights.bill_balances import REPORT as BILL_BALANCES

from services.insights.bill_charge_components import REPORT as BILL_CHARGE_COMPONENTS

from services.insights.monthly_costs import REPORT as MONTHLY_COSTS

from services.insights.due_calendar import REPORT as DUE_CALENDAR

from services.insights.payment_register import REPORT as PAYMENT_REGISTER

from services.insights.payment_verification import REPORT as PAYMENT_VERIFICATION

from services.insights.payment_reconciliation import REPORT as PAYMENT_RECONCILIATION

from services.insights.verified_unbilled import REPORT as VERIFIED_UNBILLED

from services.insights.consumption_by_period import REPORT as CONSUMPTION_BY_PERIOD

from services.insights.reading_review import REPORT as READING_REVIEW

from services.insights.reading_anomalies import REPORT as READING_ANOMALIES

from services.insights.faulty_readings import REPORT as FAULTY_READINGS

from services.insights.reading_sources import REPORT as READING_SOURCES

from services.insights.complaint_backlog import REPORT as COMPLAINT_BACKLOG

from services.insights.complaint_resolution import REPORT as COMPLAINT_RESOLUTION

from services.insights.technician_assignments import REPORT as TECHNICIAN_ASSIGNMENTS

from services.insights.field_schedule import REPORT as FIELD_SCHEDULE

from services.insights.field_completions import REPORT as FIELD_COMPLETIONS

from services.insights.field_priority import REPORT as FIELD_PRIORITY

from services.insights.field_faults import REPORT as FIELD_FAULTS

from services.insights.technician_reading_log import REPORT as TECHNICIAN_READING_LOG

REPORTS = {
    TECHNICIAN_READING_LOG.slug: TECHNICIAN_READING_LOG,
    FIELD_FAULTS.slug: FIELD_FAULTS,
    FIELD_PRIORITY.slug: FIELD_PRIORITY,
    FIELD_COMPLETIONS.slug: FIELD_COMPLETIONS,
    FIELD_SCHEDULE.slug: FIELD_SCHEDULE,
    TECHNICIAN_ASSIGNMENTS.slug: TECHNICIAN_ASSIGNMENTS,
    COMPLAINT_RESOLUTION.slug: COMPLAINT_RESOLUTION,
    COMPLAINT_BACKLOG.slug: COMPLAINT_BACKLOG,
    READING_SOURCES.slug: READING_SOURCES,
    FAULTY_READINGS.slug: FAULTY_READINGS,
    READING_ANOMALIES.slug: READING_ANOMALIES,
    READING_REVIEW.slug: READING_REVIEW,
    CONSUMPTION_BY_PERIOD.slug: CONSUMPTION_BY_PERIOD,
    VERIFIED_UNBILLED.slug: VERIFIED_UNBILLED,
    PAYMENT_RECONCILIATION.slug: PAYMENT_RECONCILIATION,
    PAYMENT_VERIFICATION.slug: PAYMENT_VERIFICATION,
    PAYMENT_REGISTER.slug: PAYMENT_REGISTER,
    DUE_CALENDAR.slug: DUE_CALENDAR,
    MONTHLY_COSTS.slug: MONTHLY_COSTS,
    BILL_CHARGE_COMPONENTS.slug: BILL_CHARGE_COMPONENTS,
    BILL_BALANCES.slug: BILL_BALANCES,
    CONSUMER_DIRECTORY_HEALTH.slug: CONSUMER_DIRECTORY_HEALTH,
    UNMETERED_CONNECTIONS.slug: UNMETERED_CONNECTIONS,
    TARIFF_REGISTRY.slug: TARIFF_REGISTRY,
    LOAD_BY_CATEGORY.slug: LOAD_BY_CATEGORY,
    CALIBRATION_REGISTER.slug: CALIBRATION_REGISTER,
    METER_INVENTORY.slug: METER_INVENTORY,
    CONNECTION_LOAD.slug: CONNECTION_LOAD,
    ZONE_INVENTORY.slug: ZONE_INVENTORY,}


def available_reports(role):
    return sorted(
        (report for report in REPORTS.values() if role in report.roles),
        key=lambda report: (report.group, report.title),
    )
