from dataclasses import asdict, dataclass, replace
import json
import sqlite3

from routing.buses import Bus, SeatRoute, parse_buses, parse_seat_routes
from routing.checks import RouteValidationError, validate_route
from routing.sources import SeatBinding, Source, parse_seat_bindings, parse_sources
from routing.storage import BusinessError, positive_id, write_transaction


@dataclass(frozen=True)
class RouteRevision:
    revision_id: int
    sources: tuple[Source, ...]
    buses: tuple[Bus, ...]
    bindings: tuple[SeatBinding, ...]
    seats: tuple[SeatRoute, ...]
    bus_order: tuple[str, ...]

    def document(self) -> dict:
        source_by_seat = {binding.id: binding.source for binding in self.bindings}
        return {
            'sources': [asdict(source) for source in self.sources],
            'buses': [
                {'id': bus.id, 'inputs': [asdict(link) for link in bus.inputs]}
                for bus in self.buses
            ],
            'seats': [dict(asdict(seat), source=source_by_seat[seat.id]) for seat in self.seats],
        }


def initialize_revisions(database: sqlite3.Connection) -> None:
    database.executescript('''
        CREATE TABLE IF NOT EXISTS route_revisions (
            revision_id INTEGER PRIMARY KEY AUTOINCREMENT,
            builtin_key TEXT UNIQUE,
            document TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS route_seats (
            revision_id INTEGER NOT NULL REFERENCES route_revisions,
            seat TEXT NOT NULL,
            PRIMARY KEY (revision_id, seat)
        );
        CREATE TABLE IF NOT EXISTS workspace_route (
            singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
            revision_id INTEGER NOT NULL REFERENCES route_revisions
        );
    ''')


def _parse_revision(document: dict, revision_id: int) -> RouteRevision:
    if not isinstance(document, dict):
        raise RouteValidationError('a route must be an object')
    try:
        sources = parse_sources(document.get('sources'))
        buses = parse_buses(document.get('buses'))
        bindings = parse_seat_bindings(document.get('seats'))
        seats = parse_seat_routes(document.get('seats'))
    except ValueError as error:
        raise RouteValidationError(str(error)) from error
    order = validate_route(sources, buses, bindings, seats)
    return RouteRevision(revision_id, sources, buses, bindings, seats, order)


def insert_revision(database: sqlite3.Connection, document: dict, builtin_key: str | None = None) -> RouteRevision:
    """Insert a validated revision and its seat index in the caller's transaction."""
    revision = _parse_revision(document, 0)
    cursor = database.execute(
        'INSERT INTO route_revisions (builtin_key, document) VALUES (?, ?)',
        (builtin_key, json.dumps(revision.document())),
    )
    revision_id = cursor.lastrowid
    database.executemany(
        'INSERT INTO route_seats (revision_id, seat) VALUES (?, ?)',
        ((revision_id, binding.id) for binding in revision.bindings),
    )
    return replace(revision, revision_id=revision_id)


def route_save(database: sqlite3.Connection, document: dict) -> RouteRevision:
    with write_transaction(database):
        revision = insert_revision(database, document)
        database.execute('''
            INSERT INTO workspace_route (singleton, revision_id) VALUES (1, ?)
            ON CONFLICT (singleton) DO UPDATE SET revision_id = excluded.revision_id
        ''', (revision.revision_id,))
    return revision


def get_route_revision(database: sqlite3.Connection, revision_id: int) -> RouteRevision:
    positive_id(revision_id, 'revision_id')
    row = database.execute(
        'SELECT document FROM route_revisions WHERE revision_id = ?', (revision_id,),
    ).fetchone()
    if row is None:
        raise BusinessError('not_found', 'route revision does not exist')
    return _parse_revision(json.loads(row['document']), revision_id)


def publication_watermark(database: sqlite3.Connection) -> int:
    return database.execute('''
        SELECT COALESCE(MAX(revision_id), 0) FROM route_revisions WHERE builtin_key IS NULL
    ''').fetchone()[0]


def select_route_for_new_frame(database: sqlite3.Connection, opening_revision: int, watermark: int) -> int:
    latest = publication_watermark(database)
    return latest if latest > watermark else opening_revision


def list_revision_seats(database: sqlite3.Connection, revision_id: int) -> tuple[str, ...]:
    rows = database.execute('''
        SELECT seat FROM route_seats WHERE revision_id = ? ORDER BY seat
    ''', (revision_id,))
    return tuple(row['seat'] for row in rows)
