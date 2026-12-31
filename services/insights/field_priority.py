"""Field priority workload: High or critical maintenance cases still requiring action."""
from services.insights.core import Report


REPORT = Report(
    slug='field-priority',
    title='Field priority workload',
    description='High or critical maintenance cases still requiring action.',
    roles=('admin', 'technician'),
    columns=(
        'Request', 'Technician', 'Priority', 'Type', 'Status',
    ),
    sql="""
        SELECT m.request_code AS label,t.employee_code,m.priority,m.maintenance_type,m.status
         FROM maintenance_records m JOIN technicians t ON t.id=m.technician_id WHERE (:role = 'admin' OR t.user_id = :uid)
         AND m.priority IN ('high','critical') AND m.status IN ('Pending','Assigned','In Progress')
    """,
    group='Field operations',
)
