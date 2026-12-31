"""Service area inventory: Consumer and connection counts by service area, including active connections."""
from services.insights.core import Report


REPORT = Report(
    slug='zone-inventory',
    title='Service area inventory',
    description='Consumer and connection counts by service area, including active connections.',
    roles=('admin',),
    columns=(
        'Service area', 'Consumers', 'Connections', 'Active connections',
    ),
    sql="""
        SELECT c.service_area AS label, COUNT(DISTINCT c.id), COUNT(n.id),
         SUM(CASE WHEN n.status = 'active' THEN 1 ELSE 0 END)
         FROM consumers c LEFT JOIN connections n ON n.consumer_id = c.id GROUP BY c.service_area
    """,
    group='Grid assets',
)
