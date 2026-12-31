"""Meter inventory: Meter type, condition and latest registered reading, by meter."""
from services.insights.core import Report


REPORT = Report(
    slug='meter-inventory',
    title='Meter inventory',
    description='Meter type, condition and latest registered reading, by meter.',
    roles=('admin', 'billing_officer', 'consumer'),
    columns=(
        'Meter', 'Type', 'Status', 'Register kWh',
    ),
    sql="""
        SELECT m.meter_number AS label,m.meter_type,m.status,m.current_reading
         FROM meters m JOIN connections n ON n.id=m.connection_id JOIN consumers c ON c.id=n.consumer_id WHERE (:role = 'admin' OR (:role = 'consumer' AND c.user_id = :uid) OR (:role = 'billing_officer' AND c.assigned_billing_officer_id = :uid))
    """,
    group='Grid assets',
)
