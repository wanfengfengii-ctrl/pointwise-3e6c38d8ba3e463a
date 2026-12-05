from dataclasses import dataclass
import sqlite3

from routing.revisions import get_route_revision, publication_watermark
from routing.storage import BusinessError, positive_id, write_transaction


@dataclass(frozen=True)
class TakeSession:
    take_id: int
    revision_id: int
    opening_watermark: int


def initialize_takes(database: sqlite3.Connection) -> None:
    database.execute('''
        CREATE TABLE IF NOT EXISTS takes (
            take_id INTEGER PRIMARY KEY AUTOINCREMENT,
            revision_id INTEGER NOT NULL REFERENCES route_revisions,
            opening_watermark INTEGER NOT NULL
        )
    ''')


def open_take(database: sqlite3.Connection, revision_id: int) -> TakeSession:
    with write_transaction(database):
        revision = get_route_revision(database, revision_id)
        watermark = publication_watermark(database)
        cursor = database.execute('''
            INSERT INTO takes (revision_id, opening_watermark) VALUES (?, ?)
        ''', (revision.revision_id, watermark))
        return TakeSession(cursor.lastrowid, revision.revision_id, watermark)


def get_take(database: sqlite3.Connection, take_id: int) -> TakeSession:
    positive_id(take_id, 'take_id')
    row = database.execute('SELECT * FROM takes WHERE take_id = ?', (take_id,)).fetchone()
    if row is None:
        raise BusinessError('not_found', 'take does not exist')
    return TakeSession(**dict(row))
