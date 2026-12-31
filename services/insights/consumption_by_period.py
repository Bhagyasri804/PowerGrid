"""Verified consumption trend: Verified energy usage by billing period; rejected and pending readings are excluded."""
from services.insights.core import Report


REPORT = Report(
    slug='consumption-by-period',
    title='Verified consumption trend',
    description='Verified energy usage by billing period; rejected and pending readings are excluded.',
    roles=('admin', 'billing_officer', 'consumer'),
    columns=(
        'Period', 'Readings', 'Units', 'Average units',
    ),
    sql="""
        SELECT r.billing_period AS label,COUNT(*),ROUND(SUM(r.consumption_units),2),ROUND(AVG(r.consumption_units),2)
         FROM meter_readings r JOIN connections n ON n.id=r.connection_id JOIN consumers c ON c.id=n.consumer_id
         WHERE (:role = 'admin' OR (:role = 'consumer' AND c.user_id = :uid) OR (:role = 'billing_officer' AND c.assigned_billing_officer_id = :uid)) AND r.status='verified' GROUP BY r.billing_period
    """,
    group='Meter intelligence',
)
