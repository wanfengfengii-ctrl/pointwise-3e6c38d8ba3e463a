from dataclasses import asdict
import sqlite3

from monitor.receipts import list_take_receipts
from review.frame_audit import build_frame_audit
from review.seat_history import build_seat_history
from review.snapshots import CloseoutSnapshot, get_closeout_snapshot, store_closeout_snapshot
from routing.storage import write_transaction
from takes.sessions import get_take


def finish_take(database: sqlite3.Connection, take_id: int) -> CloseoutSnapshot:
    with write_transaction(database):
        get_take(database, take_id)
        existing = get_closeout_snapshot(database, take_id)
        if existing is not None:
            return existing
        receipts = list_take_receipts(database, take_id)
        frames = build_frame_audit(database, take_id, receipts)
        seats = build_seat_history(frames)
        snapshot = CloseoutSnapshot(
            take_id=take_id,
            receipt_cutoff=max((receipt.receipt_id for receipt in receipts), default=0),
            frames=[asdict(entry) for entry in frames],
            seats=[asdict(history) for history in seats],
        )
        store_closeout_snapshot(database, snapshot)
        return snapshot
