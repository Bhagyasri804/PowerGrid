"""Reading capture sources: Counts and energy units by reading source and review status."""
from services.insights.core import Report


REPORT = Report(
    slug='reading-sources',
    title='Reading capture sources',
    description='Counts and energy units by reading source and review status.',
    roles=('admin',),
    columns=(
        'Source / status', 'Readings', 'Units',
    ),
    sql="""
        SELECT source || ' / ' || status AS label,COUNT(*),ROUND(SUM(consumption_units),2)
         FROM meter_readings GROUP BY source,status
    """,
    group='Meter intelligence',
)
