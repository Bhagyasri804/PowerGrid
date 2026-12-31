"""Reading integrity exceptions: Spot stored consumption values that differ from current minus previous register."""
from services.insights.core import Report


REPORT = Report(
    slug='reading-anomalies',
    title='Reading integrity exceptions',
    description='Spot stored consumption values that differ from current minus previous register.',
    roles=('admin', 'billing_officer'),
    columns=(
        'Connection', 'Period', 'Recorded units', 'Calculated units',
    ),
    sql="""
        SELECT n.connection_number AS label,r.billing_period,r.consumption_units,ROUND(r.current_reading-r.previous_reading,2)
         FROM meter_readings r JOIN connections n ON n.id=r.connection_id JOIN consumers c ON c.id=n.consumer_id
         WHERE (:role = 'admin' OR (:role = 'consumer' AND c.user_id = :uid) OR (:role = 'billing_officer' AND c.assigned_billing_officer_id = :uid)) AND ABS(r.consumption_units-(r.current_reading-r.previous_reading))>0.01
    """,
    group='Meter intelligence',
)
