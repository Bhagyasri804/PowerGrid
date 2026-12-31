"""Assignment register: Service assignments for the signed-in technician, or all assignments for administrators."""
from services.insights.core import Report


REPORT = Report(
    slug='technician-assignments',
    title='Assignment register',
    description='Service assignments for the signed-in technician, or all assignments for administrators.',
    roles=('admin', 'technician'),
    columns=(
        'Assignment', 'Employee', 'Area', 'Type', 'Status',
    ),
    sql="""
        SELECT 'Assignment ' || a.id AS label,t.employee_code,a.service_area,a.assignment_type,a.status
         FROM service_assignments a JOIN technicians t ON t.id=a.technician_id WHERE (:role = 'admin' OR t.user_id = :uid)
    """,
    group='Field operations',
)
