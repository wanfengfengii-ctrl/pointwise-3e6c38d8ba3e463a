from dataclasses import dataclass
import json
import sqlite3

from routing.revisions import get_route_revision, select_route_for_new_frame
from routing.sources import required_source_ids
from routing.storage import BusinessError, positive_id, write_transaction
from takes.collection import missing_sources
from takes.frames import load_collected_frame
from takes.sequence import allocate_frozen_sequence
from takes.sessions import get_take


@dataclass(frozen=True)
class FrozenFrameRef:
    take_id: int
    frame_id: int
    revision_id: int
    sequence: int


@dataclass(frozen=True)
class FrozenFrame:
    ref: FrozenFrameRef
    samples: dict[str, int]


def initialize_frozen_frames(database: sqlite3.Connection) -> None:
    database.execute('''
        CREATE TABLE IF NOT EXISTS frozen_frames (
            take_id INTEGER NOT NULL,
            frame_id INTEGER NOT NULL,
            revision_id INTEGER NOT NULL REFERENCES route_revisions,
            sequence INTEGER NOT NULL,
            samples_hex TEXT NOT NULL,
            PRIMARY KEY (take_id, frame_id),
            UNIQUE (take_id, sequence),
            FOREIGN KEY (take_id, frame_id) REFERENCES collected_frames
        )
    ''')


def get_frozen_frame_ref(database: sqlite3.Connection, take_id: int, frame_id: int) -> FrozenFrameRef | None:
    row = database.execute('''
        SELECT take_id, frame_id, revision_id, sequence FROM frozen_frames
        WHERE take_id = ? AND frame_id = ?
    ''', (take_id, frame_id)).fetchone()
    return None if row is None else FrozenFrameRef(**dict(row))


def get_frozen_frame(database: sqlite3.Connection, take_id: int, frame_id: int) -> FrozenFrame:
    row = database.execute('''
        SELECT revision_id, sequence, samples_hex FROM frozen_frames
        WHERE take_id = ? AND frame_id = ?
    ''', (take_id, frame_id)).fetchone()
    if row is None:
        raise BusinessError('waiting', 'the frame has not been frozen')
    ref = FrozenFrameRef(take_id, frame_id, row['revision_id'], row['sequence'])
    samples = {source: int(value, 16) for source, value in json.loads(row['samples_hex']).items()}
    return FrozenFrame(ref, samples)


def frame_freeze(database: sqlite3.Connection, take_id: int, frame_id: int) -> FrozenFrameRef:
    positive_id(frame_id, 'frame_id')
    with write_transaction(database):
        take = get_take(database, take_id)
        existing = get_frozen_frame_ref(database, take_id, frame_id)
        if existing is not None:
            return existing

        collected = load_collected_frame(database, take_id, frame_id)
        if collected is None:
            revision_id = select_route_for_new_frame(database, take.revision_id, take.opening_watermark)
            samples = {}
        else:
            revision_id = collected.revision_id
            samples = collected.samples
        required = required_source_ids(get_route_revision(database, revision_id).sources)
        missing = missing_sources(required, samples)
        if missing:
            raise BusinessError('waiting', 'the frame is missing sources', missing_sources=missing)

        sequence = allocate_frozen_sequence(database, take_id)
        samples_hex = {source: format(value, 'x') for source, value in samples.items()}
        database.execute('''
            INSERT INTO frozen_frames (take_id, frame_id, revision_id, sequence, samples_hex)
            VALUES (?, ?, ?, ?, ?)
        ''', (take_id, frame_id, revision_id, sequence, json.dumps(samples_hex)))
        return FrozenFrameRef(take_id, frame_id, revision_id, sequence)
