from dataclasses import dataclass
import json
import sqlite3


@dataclass(frozen=True)
class CloseoutSnapshot:
    take_id: int
    receipt_cutoff: int
    frames: list[dict]
    seats: list[dict]


def initialize_snapshots(database: sqlite3.Connection) -> None:
    database.execute('''
        CREATE TABLE IF NOT EXISTS closeouts (
            take_id INTEGER PRIMARY KEY REFERENCES takes,
            receipt_cutoff INTEGER NOT NULL,
            frames TEXT NOT NULL,
            seats TEXT NOT NULL
        )
    ''')


def store_closeout_snapshot(database: sqlite3.Connection, snapshot: CloseoutSnapshot) -> None:
    database.execute('''
        INSERT INTO closeouts (take_id, receipt_cutoff, frames, seats) VALUES (?, ?, ?, ?)
    ''', (snapshot.take_id, snapshot.receipt_cutoff, json.dumps(snapshot.frames), json.dumps(snapshot.seats)))


def get_closeout_snapshot(database: sqlite3.Connection, take_id: int) -> CloseoutSnapshot | None:
    row = database.execute('SELECT * FROM closeouts WHERE take_id = ?', (take_id,)).fetchone()
    if row is None:
        return None
    return CloseoutSnapshot(take_id, row['receipt_cutoff'], json.loads(row['frames']), json.loads(row['seats']))
