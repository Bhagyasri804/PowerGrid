"""Outstanding balances: Open bill balances after recorded payments, excluding cancelled bills."""
from services.insights.core import Report


REPORT = Report(
    slug='bill-balances',
    title='Outstanding balances',
    description='Open bill balances after recorded payments, excluding cancelled bills.',
    roles=('admin', 'billing_officer', 'consumer'),
    columns=(
        'Bill', 'Period', 'Total', 'Paid', 'Outstanding',
    ),
    sql="""
        SELECT b.bill_number AS label,b.billing_period,b.total_amount,b.amount_paid,
         ROUND(MAX(b.total_amount-b.amount_paid,0),2)
         FROM bills b JOIN consumers c ON c.id=b.consumer_id WHERE (:role = 'admin' OR (:role = 'consumer' AND c.user_id = :uid) OR (:role = 'billing_officer' AND c.assigned_billing_officer_id = :uid)) AND b.status NOT IN ('paid','cancelled')
    """,
    group='Billing intelligence',
)
