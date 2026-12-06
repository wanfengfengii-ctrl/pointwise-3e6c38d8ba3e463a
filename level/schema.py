import sqlite3


def initialize_level_tables(database: sqlite3.Connection) -> None:
    """Create the level-check tables in a mixer or seat SQLite library.

    The desk uses ``level_checks``/``level_returns``; a seat workbench uses
    ``level_offers``/``level_claims``.  Creating all of them in every library
    keeps startup initialization uniform and is harmless on either role.
    """
    database.executescript('''
        CREATE TABLE IF NOT EXISTS level_checks (
            check_id INTEGER PRIMARY KEY,
            take_id INTEGER NOT NULL,
            frame_id INTEGER NOT NULL,
            revision_id INTEGER NOT NULL,
            sequence INTEGER NOT NULL,
            policy_kind TEXT NOT NULL CHECK (policy_kind IN ('independent', 'fixed', 'coordinated')),
            first_seat TEXT,
            request_json TEXT NOT NULL,
            offer_json TEXT NOT NULL,
            response_json TEXT NOT NULL,
            UNIQUE (take_id, frame_id)
        );
        CREATE TABLE IF NOT EXISTS level_returns (
            check_id INTEGER NOT NULL REFERENCES level_checks(check_id),
            seat TEXT NOT NULL,
            receipt_json TEXT NOT NULL,
            ack_json TEXT NOT NULL,
            PRIMARY KEY (check_id, seat)
        );
        CREATE TABLE IF NOT EXISTS level_offers (
            check_id INTEGER PRIMARY KEY,
            seat TEXT NOT NULL,
            offer_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS level_claims (
            local_id INTEGER PRIMARY KEY AUTOINCREMENT,
            check_id INTEGER NOT NULL,
            seat TEXT NOT NULL,
            candidate_id TEXT NOT NULL,
            receipt_id INTEGER NOT NULL UNIQUE,
            receipt_json TEXT,
            request_json TEXT NOT NULL,
            peer_receipt_json TEXT,
            UNIQUE (check_id, seat)
        );
    ''')
