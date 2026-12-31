"""Consumer account status: Count consumers and accounts without a billing officer by service area."""
from services.insights.core import Report


REPORT = Report(
    slug='consumer-directory-health',
    title='Consumer account status',
    description='Count consumers and accounts without a billing officer by service area.',
    roles=('admin',),
    columns=(
        'Service area', 'Accounts', 'Active', 'Unassigned billing officer',
    ),
    sql="""
        SELECT service_area AS label,COUNT(*),SUM(status='active'),
         SUM(assigned_billing_officer_id IS NULL) FROM consumers GROUP BY service_area
    """,
    group='Grid assets',
)
