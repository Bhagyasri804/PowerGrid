"""Unmetered connections: Locate service connections that do not have a meter record."""
from services.insights.core import Report


REPORT = Report(
    slug='unmetered-connections',
    title='Unmetered connections',
    description='Locate service connections that do not have a meter record.',
    roles=('admin',),
    columns=(
        'Connection', 'Service area', 'Status', 'Sanctioned kW',
    ),
    sql="""
        SELECT n.connection_number AS label,n.service_area,n.status,n.sanctioned_load_kw
         FROM connections n LEFT JOIN meters m ON m.connection_id=n.id WHERE m.id IS NULL
    """,
    group='Grid assets',
)
