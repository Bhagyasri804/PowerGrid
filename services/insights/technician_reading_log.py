"""Technician capture log: Reading capture history restricted to the technician who recorded the reading."""
from services.insights.core import Report


REPORT = Report(
    slug='technician-reading-log',
    title='Technician capture log',
    description='Reading capture history restricted to the technician who recorded the reading.',
    roles=('admin', 'technician'),
    columns=(
        'Connection / period', 'Date', 'Units', 'Status',
    ),
    sql="""
        SELECT n.connection_number || ' / ' || r.billing_period AS label,r.reading_date,r.consumption_units,r.status
         FROM meter_readings r JOIN connections n ON n.id=r.connection_id
         WHERE (:role='admin' OR r.recorded_by=:uid) AND r.source='technician'
    """,
    group='Field operations',
)
