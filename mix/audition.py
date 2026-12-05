import sqlite3

from mix.render import render_buses
from routing.revisions import get_route_revision
from routing.sources import required_source_ids
from routing.storage import BusinessError


def audition(database: sqlite3.Connection, revision_id: int, samples: dict[str, int]) -> dict[str, int]:
    revision = get_route_revision(database, revision_id)
    if not isinstance(samples, dict):
        raise BusinessError('invalid', 'samples must be an object keyed by source')
    required = required_source_ids(revision.sources)
    missing = [source for source in required if source not in samples]
    if missing:
        raise BusinessError('invalid', 'audition is missing source samples', missing_sources=missing)
    if samples.keys() != set(required):
        raise BusinessError('invalid', 'audition contains an unknown source')
    if any(type(value) is not int for value in samples.values()):
        raise BusinessError('invalid', 'every dry sample must be an integer')
    outputs = render_buses(revision.buses, revision.bus_order, samples)
    return {seat.id: outputs[seat.output_bus] for seat in revision.seats}
