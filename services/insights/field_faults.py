"""Maintenance meter condition: Maintenance records documenting faulty or damaged meter condition."""
from services.insights.core import Report


REPORT = Report(
    slug='field-faults',
    title='Maintenance meter condition',
    description='Maintenance records documenting faulty or damaged meter condition.',
    roles=('admin', 'technician'),
    columns=(
        'Request', 'Technician', 'Meter condition', 'Status',
    ),
    sql="""
        SELECT m.request_code AS label,t.employee_code,m.meter_condition,m.status
         FROM maintenance_records m JOIN technicians t ON t.id=m.technician_id WHERE (:role = 'admin' OR t.user_id = :uid) AND m.meter_condition IN ('faulty','damaged')
    """,
    group='Field operations',
)
