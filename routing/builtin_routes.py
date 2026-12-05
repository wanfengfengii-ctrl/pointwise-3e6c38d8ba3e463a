from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3

from routing.revisions import insert_revision
from routing.storage import write_transaction


ROUTES_PATH = Path(__file__).resolve().parents[1] / 'fixtures' / 'routes.json'
DEFAULT_KEY = 'duplex'


@dataclass(frozen=True)
class BuiltinRoute:
    key: str
    document: dict


def load_builtin_routes(path: Path = ROUTES_PATH) -> tuple[BuiltinRoute, ...]:
    with path.open(encoding='utf-8') as fixture:
        entries = json.load(fixture)
    if not isinstance(entries, dict) or DEFAULT_KEY not in entries:
        raise ValueError('built-in routes must include the default route')
    return tuple(BuiltinRoute(key, document) for key, document in entries.items())


def initialize_builtin_routes(database: sqlite3.Connection) -> None:
    routes = load_builtin_routes()
    with write_transaction(database):
        database.execute('''
            CREATE TABLE IF NOT EXISTS builtin_routes (
                key TEXT PRIMARY KEY,
                revision_id INTEGER NOT NULL UNIQUE REFERENCES route_revisions
            )
        ''')
        for route in routes:
            registered = database.execute(
                'SELECT revision_id FROM builtin_routes WHERE key = ?', (route.key,),
            ).fetchone()
            if registered is not None:
                continue
            retained = database.execute(
                'SELECT revision_id FROM route_revisions WHERE builtin_key = ?', (route.key,),
            ).fetchone()
            if retained is None:
                revision_id = insert_revision(database, route.document, route.key).revision_id
            else:
                revision_id = retained['revision_id']
            database.execute(
                'INSERT INTO builtin_routes (key, revision_id) VALUES (?, ?)', (route.key, revision_id),
            )
        database.execute('''
            INSERT INTO workspace_route (singleton, revision_id)
            SELECT 1, revision_id FROM builtin_routes WHERE key = ?
            ON CONFLICT (singleton) DO NOTHING
        ''', (DEFAULT_KEY,))


def list_workspace_routes(database: sqlite3.Connection) -> dict:
    current = database.execute('SELECT revision_id FROM workspace_route WHERE singleton = 1').fetchone()
    builtins = database.execute('SELECT key, revision_id FROM builtin_routes ORDER BY key')
    return {
        'current_revision_id': current['revision_id'],
        'builtin_revisions': {item['key']: item['revision_id'] for item in builtins},
    }
