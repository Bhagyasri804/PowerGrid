"""Payment verification queue: Review pending payment records, separated from settled collections."""
from services.insights.core import Report


REPORT = Report(
    slug='payment-verification',
    title='Payment verification queue',
    description='Review pending payment records, separated from settled collections.',
    roles=('admin', 'billing_officer'),
    columns=(
        'Receipt', 'Bill', 'Amount', 'Method',
    ),
    sql="""
        SELECT p.receipt_number AS label,b.bill_number,p.amount,p.payment_method
         FROM payments p JOIN bills b ON b.id=p.bill_id JOIN consumers c ON c.id=p.consumer_id
         WHERE (:role = 'admin' OR (:role = 'consumer' AND c.user_id = :uid) OR (:role = 'billing_officer' AND c.assigned_billing_officer_id = :uid)) AND p.status='Pending'
    """,
    group='Billing intelligence',
)
