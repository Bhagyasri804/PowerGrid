"""Verified unbilled readings: Verified readings that do not yet have a bill for the connection and period."""
from services.insights.core import Report


REPORT = Report(
    slug='verified-unbilled',
    title='Verified unbilled readings',
    description='Verified readings that do not yet have a bill for the connection and period.',
    roles=('admin', 'billing_officer'),
    columns=(
        'Connection / period', 'Units', 'Reading date',
    ),
    sql="""
        SELECT n.connection_number || ' / ' || r.billing_period AS label,r.consumption_units,r.reading_date
         FROM meter_readings r JOIN connections n ON n.id=r.connection_id JOIN consumers c ON c.id=n.consumer_id
         LEFT JOIN bills b ON b.connection_id=r.connection_id AND b.billing_period=r.billing_period
         WHERE (:role = 'admin' OR (:role = 'consumer' AND c.user_id = :uid) OR (:role = 'billing_officer' AND c.assigned_billing_officer_id = :uid)) AND r.status='verified' AND b.id IS NULL
    """,
    group='Billing intelligence',
)
