"""Field schedule: Scheduled maintenance visits not yet completed or rejected."""
from services.insights.core import Report


REPORT = Report(
    slug='field-schedule',
    title='Field schedule',
    description='Scheduled maintenance visits not yet completed or rejected.',
    roles=('admin', 'technician'),
    columns=(
        'Request', 'Technician', 'Date', 'Priority', 'Status',
    ),
    sql="""
        SELECT m.request_code AS label,t.employee_code,m.scheduled_date,m.priority,m.status
         FROM maintenance_records m JOIN technicians t ON t.id=m.technician_id WHERE (:role = 'admin' OR t.user_id = :uid)
         AND m.status NOT IN ('Completed','Rejected') AND m.scheduled_date IS NOT NULL
    """,
    group='Field operations',
)
