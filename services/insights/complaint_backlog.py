"""Open complaint backlog: Unresolved consumer complaints, prioritization and creation time."""
from services.insights.core import Report


REPORT = Report(
    slug='complaint-backlog',
    title='Open complaint backlog',
    description='Unresolved consumer complaints, prioritization and creation time.',
    roles=('admin', 'billing_officer', 'consumer'),
    columns=(
        'Complaint', 'Category', 'Priority', 'Status', 'Created',
    ),
    sql="""
        SELECT q.complaint_code AS label,q.category,q.priority,q.status,q.created_at
         FROM complaints q JOIN consumers c ON c.id=q.consumer_id WHERE (:role = 'admin' OR (:role = 'consumer' AND c.user_id = :uid) OR (:role = 'billing_officer' AND c.assigned_billing_officer_id = :uid)) AND q.status IN ('Pending','Assigned','In Progress')
    """,
    group='Service operations',
)
