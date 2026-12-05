import sqlite3


def allocate_frozen_sequence(database: sqlite3.Connection, take_id: int) -> int:
    """Choose the next sequence while the caller holds the freeze write transaction."""
    row = database.execute('''
        SELECT COALESCE(MAX(sequence), 0) + 1 FROM frozen_frames WHERE take_id = ?
    ''', (take_id,)).fetchone()
    return row[0]


def list_frozen_in_order(database: sqlite3.Connection, take_id: int) -> list[sqlite3.Row]:
    return database.execute('''
        SELECT take_id, frame_id, revision_id, sequence FROM frozen_frames
        WHERE take_id = ? ORDER BY sequence
    ''', (take_id,)).fetchall()
