"""Payment receipt register: Receipt, payment method, amount and settlement status for authorized accounts."""
from services.insights.core import Report


REPORT = Report(
    slug='payment-register',
    title='Payment receipt register',
    description='Receipt, payment method, amount and settlement status for authorized accounts.',
    roles=('admin', 'billing_officer', 'consumer'),
    columns=(
        'Receipt', 'Method', 'Amount', 'Status', 'Payment date',
    ),
    sql="""
        SELECT p.receipt_number AS label,p.payment_method,p.amount,p.status,p.payment_date
         FROM payments p JOIN consumers c ON c.id=p.consumer_id WHERE (:role = 'admin' OR (:role = 'consumer' AND c.user_id = :uid) OR (:role = 'billing_officer' AND c.assigned_billing_officer_id = :uid))
    """,
    group='Billing intelligence',
)
