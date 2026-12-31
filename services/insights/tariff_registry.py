"""Tariff comparison: Compare fixed charge, tax percentage, grace period and active tariffs."""
from services.insights.core import Report


REPORT = Report(
    slug='tariff-registry',
    title='Tariff comparison',
    description='Compare fixed charge, tax percentage, grace period and active tariffs.',
    roles=('admin',),
    columns=(
        'Tariff', 'Category', 'Fixed charge', 'Tax %', 'Grace days', 'Active',
    ),
    sql="""
        SELECT name AS label,connection_type,fixed_charge,tax_percent,grace_days,
         CASE WHEN is_active=1 THEN 'Yes' ELSE 'No' END FROM tariffs
    """,
    group='Grid assets',
)
