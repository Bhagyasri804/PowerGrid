"""Flagged meter readings: Readings explicitly marked faulty with current review status."""
from services.insights.core import Report


REPORT = Report(
    slug='faulty-readings',
    title='Flagged meter readings',
    description='Readings explicitly marked faulty with current review status.',
    roles=('admin', 'billing_officer'),
    columns=(
        'Connection', 'Period', 'Units', 'Status',
    ),
    sql="""
        SELECT n.connection_number AS label,r.billing_period,r.consumption_units,r.status
         FROM meter_readings r JOIN connections n ON n.id=r.connection_id JOIN consumers c ON c.id=n.consumer_id
         WHERE (:role = 'admin' OR (:role = 'consumer' AND c.user_id = :uid) OR (:role = 'billing_officer' AND c.assigned_billing_officer_id = :uid)) AND r.is_faulty=1
    """,
    group='Meter intelligence',
)
