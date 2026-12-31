"""Monthly bill totals: Aggregate issued electricity bills by billing period, excluding cancelled records."""
from services.insights.core import Report


REPORT = Report(
    slug='monthly-costs',
    title='Monthly bill totals',
    description='Aggregate issued electricity bills by billing period, excluding cancelled records.',
    roles=('admin', 'billing_officer', 'consumer'),
    columns=(
        'Billing period', 'Bills', 'Units', 'Total', 'Paid',
    ),
    sql="""
        SELECT b.billing_period AS label,COUNT(*),ROUND(SUM(b.units_consumed),2),
         ROUND(SUM(b.total_amount),2),ROUND(SUM(b.amount_paid),2)
         FROM bills b JOIN consumers c ON c.id=b.consumer_id WHERE (:role = 'admin' OR (:role = 'consumer' AND c.user_id = :uid) OR (:role = 'billing_officer' AND c.assigned_billing_officer_id = :uid)) AND b.status!='cancelled' GROUP BY b.billing_period
    """,
    group='Billing intelligence',
)
