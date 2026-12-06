from contextlib import contextmanager
from pathlib import Path
import sqlite3


class BusinessError(Exception):
    def __init__(self, code: str, message: str, http_status: int | None = None, **details):
        super().__init__(message)
        self.code = code
        self.http_status = http_status
        self.details = details


def positive_id(value, field: str) -> int:
    if type(value) is not int or not 0 < value <= (1 << 63) - 1:
        raise BusinessError('invalid', f'{field} must be a positive SQLite integer')
    return value


def open_database(path: str | Path) -> sqlite3.Connection:
    database = sqlite3.connect(path, timeout=10, isolation_level=None)
    database.row_factory = sqlite3.Row
    try:
        database.execute('PRAGMA foreign_keys = ON')
    except BaseException:
        database.close()
        raise
    return database


@contextmanager
def _transaction(database: sqlite3.Connection, begin: str):
    database.execute(begin)
    try:
        yield database
        database.commit()
    except BaseException:
        database.rollback()
        raise


def write_transaction(database: sqlite3.Connection):
    return _transaction(database, 'BEGIN IMMEDIATE')


def read_transaction(database: sqlite3.Connection):
    return _transaction(database, 'BEGIN')
