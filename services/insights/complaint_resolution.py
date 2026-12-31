"""Complaint resolution history: Resolved complaints and time to recorded resolution in hours."""
from services.insights.core import Report


REPORT = Report(
    slug='complaint-resolution',
    title='Complaint resolution history',
    description='Resolved complaints and time to recorded resolution in hours.',
    roles=('admin', 'billing_officer', 'consumer'),
    columns=(
        'Complaint', 'Category', 'Resolved at', 'Resolution hours',
    ),
    sql="""
        SELECT q.complaint_code AS label,q.category,q.resolved_at,
         ROUND((julianday(q.resolved_at)-julianday(q.created_at))*24,1)
         FROM complaints q JOIN consumers c ON c.id=q.consumer_id WHERE (:role = 'admin' OR (:role = 'consumer' AND c.user_id = :uid) OR (:role = 'billing_officer' AND c.assigned_billing_officer_id = :uid)) AND q.status IN ('Resolved','Closed') AND q.resolved_at IS NOT NULL
    """,
    group='Service operations',
)
