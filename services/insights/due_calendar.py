"""Bill due calendar: Upcoming and past due dates for unpaid, non-cancelled bills."""
from services.insights.core import Report


REPORT = Report(
    slug='due-calendar',
    title='Bill due calendar',
    description='Upcoming and past due dates for unpaid, non-cancelled bills.',
    roles=('admin', 'billing_officer', 'consumer'),
    columns=(
        'Bill', 'Due date', 'Status', 'Balance',
    ),
    sql="""
        SELECT b.bill_number AS label,b.due_date,b.status,ROUND(MAX(b.total_amount-b.amount_paid,0),2)
         FROM bills b JOIN consumers c ON c.id=b.consumer_id WHERE (:role = 'admin' OR (:role = 'consumer' AND c.user_id = :uid) OR (:role = 'billing_officer' AND c.assigned_billing_officer_id = :uid)) AND b.status IN ('pending','partial','overdue')
    """,
    group='Billing intelligence',
)
