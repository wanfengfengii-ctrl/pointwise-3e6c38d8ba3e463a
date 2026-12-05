from dataclasses import dataclass
import sqlite3

from routing.storage import BusinessError, positive_id
from takes.freeze import FrozenFrameRef


@dataclass(frozen=True)
class Receipt:
    receipt_id: int
    seat: str
    mode: str
    cue: int
    sample: int
    frame: FrozenFrameRef


def initialize_receipts(database: sqlite3.Connection) -> None:
    database.executescript('''
        CREATE TABLE IF NOT EXISTS receipts (
            receipt_id INTEGER PRIMARY KEY AUTOINCREMENT,
            take_id INTEGER NOT NULL,
            frame_id INTEGER NOT NULL,
            revision_id INTEGER NOT NULL REFERENCES route_revisions,
            sequence INTEGER NOT NULL,
            seat TEXT NOT NULL,
            mode TEXT NOT NULL CHECK (mode IN ('normal', 'no_self')),
            cue INTEGER NOT NULL CHECK (cue BETWEEN -128 AND 127),
            sample INTEGER NOT NULL CHECK (sample BETWEEN -128 AND 127),
            FOREIGN KEY (take_id, frame_id) REFERENCES frozen_frames,
            FOREIGN KEY (revision_id, seat) REFERENCES route_seats
        );
        CREATE INDEX IF NOT EXISTS receipts_by_take ON receipts (take_id, receipt_id);
    ''')


def issue_receipt(
    database: sqlite3.Connection, frame: FrozenFrameRef, seat: str, mode: str, cue: int, sample: int,
) -> Receipt:
    cursor = database.execute('''
        INSERT INTO receipts (take_id, frame_id, revision_id, sequence, seat, mode, cue, sample)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    ''', (frame.take_id, frame.frame_id, frame.revision_id, frame.sequence, seat, mode, cue, sample))
    return Receipt(cursor.lastrowid, seat, mode, cue, sample, frame)


def _read_receipt(row: sqlite3.Row) -> Receipt:
    frame = FrozenFrameRef(row['take_id'], row['frame_id'], row['revision_id'], row['sequence'])
    return Receipt(row['receipt_id'], row['seat'], row['mode'], row['cue'], row['sample'], frame)


def receipt_get(database: sqlite3.Connection, receipt_id: int) -> Receipt:
    positive_id(receipt_id, 'receipt_id')
    row = database.execute('SELECT * FROM receipts WHERE receipt_id = ?', (receipt_id,)).fetchone()
    if row is None:
        raise BusinessError('not_found', 'receipt does not exist')
    return _read_receipt(row)


def list_take_receipts(database: sqlite3.Connection, take_id: int) -> list[Receipt]:
    rows = database.execute('SELECT * FROM receipts WHERE take_id = ? ORDER BY receipt_id', (take_id,))
    return [_read_receipt(row) for row in rows]
