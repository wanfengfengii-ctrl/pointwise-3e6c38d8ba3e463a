from dataclasses import dataclass
import sqlite3

from routing.revisions import get_route_revision, select_route_for_new_frame
from routing.sources import required_source_ids
from routing.storage import BusinessError, positive_id, write_transaction
from takes.collection import CollectionProgress, accept_source_sample, missing_sources
from takes.sessions import get_take


@dataclass(frozen=True)
class CollectedFrame:
    take_id: int
    frame_id: int
    revision_id: int
    samples: dict[str, int]


def initialize_frames(database: sqlite3.Connection) -> None:
    database.executescript('''
        CREATE TABLE IF NOT EXISTS collected_frames (
            take_id INTEGER NOT NULL REFERENCES takes,
            frame_id INTEGER NOT NULL,
            revision_id INTEGER NOT NULL REFERENCES route_revisions,
            PRIMARY KEY (take_id, frame_id)
        );
        CREATE TABLE IF NOT EXISTS collected_samples (
            take_id INTEGER NOT NULL,
            frame_id INTEGER NOT NULL,
            source TEXT NOT NULL,
            sample_hex TEXT NOT NULL,
            PRIMARY KEY (take_id, frame_id, source),
            FOREIGN KEY (take_id, frame_id) REFERENCES collected_frames
        );
    ''')


def load_collected_frame(database: sqlite3.Connection, take_id: int, frame_id: int) -> CollectedFrame | None:
    key = (take_id, frame_id)
    frame = database.execute('''
        SELECT revision_id FROM collected_frames WHERE take_id = ? AND frame_id = ?
    ''', key).fetchone()
    if frame is None:
        return None
    rows = database.execute('''
        SELECT source, sample_hex FROM collected_samples WHERE take_id = ? AND frame_id = ?
    ''', key)
    samples = {row['source']: int(row['sample_hex'], 16) for row in rows}
    return CollectedFrame(take_id, frame_id, frame['revision_id'], samples)


def frame_submit(
    database: sqlite3.Connection, take_id: int, frame_id: int, source: str, sample: int,
) -> CollectionProgress:
    positive_id(frame_id, 'frame_id')
    with write_transaction(database):
        take = get_take(database, take_id)
        frozen = database.execute('''
            SELECT 1 FROM frozen_frames WHERE take_id = ? AND frame_id = ?
        ''', (take_id, frame_id)).fetchone()
        if frozen is not None:
            raise BusinessError('frozen', 'the frame is already frozen')

        collected = load_collected_frame(database, take_id, frame_id)
        if collected is None:
            revision_id = select_route_for_new_frame(database, take.revision_id, take.opening_watermark)
            samples = {}
        else:
            revision_id = collected.revision_id
            samples = collected.samples
        required = required_source_ids(get_route_revision(database, revision_id).sources)
        accept_source_sample(required, samples, source, sample)

        if collected is None:
            database.execute('''
                INSERT INTO collected_frames (take_id, frame_id, revision_id) VALUES (?, ?, ?)
            ''', (take_id, frame_id, revision_id))
        database.execute('''
            INSERT INTO collected_samples (take_id, frame_id, source, sample_hex) VALUES (?, ?, ?, ?)
            ON CONFLICT (take_id, frame_id, source) DO UPDATE SET sample_hex = excluded.sample_hex
        ''', (take_id, frame_id, source, format(sample, 'x')))

        received = tuple(name for name in required if name in samples)
        missing = missing_sources(required, samples)
        return CollectionProgress(take_id, frame_id, revision_id, received, missing, not missing)
