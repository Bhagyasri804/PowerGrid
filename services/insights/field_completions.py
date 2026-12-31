"""Completed maintenance: Completed maintenance work and recorded visit dates."""
from services.insights.core import Report


REPORT = Report(
    slug='field-completions',
    title='Completed maintenance',
    description='Completed maintenance work and recorded visit dates.',
    roles=('admin', 'technician'),
    columns=(
        'Request', 'Technician', 'Type', 'Completion', 'Meter condition',
    ),
    sql="""
        SELECT m.request_code AS label,t.employee_code,m.maintenance_type,m.completed_date,m.meter_condition
         FROM maintenance_records m JOIN technicians t ON t.id=m.technician_id WHERE (:role = 'admin' OR t.user_id = :uid) AND m.status='Completed'
    """,
    group='Field operations',
)
