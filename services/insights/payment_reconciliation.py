"""Payment reconciliation: Compare bill recorded paid amounts with the sum of settled receipts."""
from services.insights.core import Report


REPORT = Report(
    slug='payment-reconciliation',
    title='Payment reconciliation',
    description='Compare bill recorded paid amounts with the sum of settled receipts.',
    roles=('admin', 'billing_officer'),
    columns=(
        'Bill', 'Recorded paid', 'Settled receipts', 'Difference',
    ),
    sql="""
        SELECT b.bill_number AS label,b.amount_paid,
         ROUND(COALESCE(SUM(CASE WHEN p.status='Paid' THEN p.amount ELSE 0 END),0),2),
         ROUND(b.amount_paid-COALESCE(SUM(CASE WHEN p.status='Paid' THEN p.amount ELSE 0 END),0),2)
         FROM bills b JOIN consumers c ON c.id=b.consumer_id LEFT JOIN payments p ON p.bill_id=b.id
         WHERE (:role = 'admin' OR (:role = 'consumer' AND c.user_id = :uid) OR (:role = 'billing_officer' AND c.assigned_billing_officer_id = :uid)) GROUP BY b.id
    """,
    group='Billing intelligence',
)
