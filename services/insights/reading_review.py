"""Reading review queue: Pending readings and their register movement awaiting verification."""
from services.insights.core import Report


REPORT = Report(
    slug='reading-review',
    title='Reading review queue',
    description='Pending readings and their register movement awaiting verification.',
    roles=('admin', 'billing_officer'),
    columns=(
        'Connection', 'Period', 'Previous', 'Current', 'Units',
    ),
    sql="""
        SELECT n.connection_number AS label,r.billing_period,r.previous_reading,r.current_reading,r.consumption_units
         FROM meter_readings r JOIN connections n ON n.id=r.connection_id JOIN consumers c ON c.id=n.consumer_id
         WHERE (:role = 'admin' OR (:role = 'consumer' AND c.user_id = :uid) OR (:role = 'billing_officer' AND c.assigned_billing_officer_id = :uid)) AND r.status='pending'
    """,
    group='Meter intelligence',
)
