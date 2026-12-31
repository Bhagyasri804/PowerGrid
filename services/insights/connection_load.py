"""Connection capacity: Sanctioned load, connection type and status for each service connection."""
from services.insights.core import Report


REPORT = Report(
    slug='connection-load',
    title='Connection capacity',
    description='Sanctioned load, connection type and status for each service connection.',
    roles=('admin', 'billing_officer', 'consumer'),
    columns=(
        'Connection', 'Category', 'Sanctioned kW', 'Status',
    ),
    sql="""
        SELECT n.connection_number AS label,n.connection_type,n.sanctioned_load_kw,n.status
         FROM connections n JOIN consumers c ON c.id=n.consumer_id WHERE (:role = 'admin' OR (:role = 'consumer' AND c.user_id = :uid) OR (:role = 'billing_officer' AND c.assigned_billing_officer_id = :uid))
    """,
    group='Grid assets',
)
