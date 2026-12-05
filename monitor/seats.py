import sqlite3

from routing.revisions import list_revision_seats
from routing.storage import BusinessError
from takes.freeze import FrozenFrameRef


def resolve_monitor_seat(database: sqlite3.Connection, frame: FrozenFrameRef, requested: str) -> str:
    if requested not in list_revision_seats(database, frame.revision_id):
        raise BusinessError('invalid', 'seat is not in the frozen route')
    return requested
