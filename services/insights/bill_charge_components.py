"""Bill charge components: Review energy, fixed, additional, tax and late fee amounts per bill."""
from services.insights.core import Report


REPORT = Report(
    slug='bill-charge-components',
    title='Bill charge components',
    description='Review energy, fixed, additional, tax and late fee amounts per bill.',
    roles=('admin', 'billing_officer', 'consumer'),
    columns=(
        'Bill', 'Energy', 'Fixed', 'Additional', 'Tax', 'Late fee',
    ),
    sql="""
        SELECT b.bill_number AS label,b.energy_charge,b.fixed_charge,b.additional_charge,b.tax_amount,b.late_fee
         FROM bills b JOIN consumers c ON c.id=b.consumer_id WHERE (:role = 'admin' OR (:role = 'consumer' AND c.user_id = :uid) OR (:role = 'billing_officer' AND c.assigned_billing_officer_id = :uid)) AND b.status!='cancelled'
    """,
    group='Billing intelligence',
)
