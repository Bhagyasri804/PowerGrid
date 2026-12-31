"""Capacity by category: Total connected capacity, count and average load by connection category."""
from services.insights.core import Report


REPORT = Report(
    slug='load-by-category',
    title='Capacity by category',
    description='Total connected capacity, count and average load by connection category.',
    roles=('admin',),
    columns=(
        'Category', 'Connections', 'Total kW', 'Average kW',
    ),
    sql="""
        SELECT connection_type AS label,COUNT(*),ROUND(SUM(sanctioned_load_kw),2),
         ROUND(AVG(sanctioned_load_kw),2) FROM connections GROUP BY connection_type
    """,
    group='Grid assets',
)
