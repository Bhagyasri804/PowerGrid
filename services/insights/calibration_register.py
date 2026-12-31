"""Calibration register: Find installed meters with recorded or missing calibration dates."""
from services.insights.core import Report


REPORT = Report(
    slug='calibration-register',
    title='Calibration register',
    description='Find installed meters with recorded or missing calibration dates.',
    roles=('admin',),
    columns=(
        'Meter', 'Installed', 'Last calibration', 'Calibration recorded',
    ),
    sql="""
        SELECT meter_number AS label, installation_date,last_calibration_date,
         CASE WHEN last_calibration_date IS NULL THEN 'Missing' ELSE 'Recorded' END FROM meters
    """,
    group='Grid assets',
)
