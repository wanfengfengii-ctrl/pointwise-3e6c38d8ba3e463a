from dataclasses import dataclass
import sqlite3

from monitor.receipts import Receipt
from takes.freeze import FrozenFrameRef
from takes.sequence import list_frozen_in_order


@dataclass(frozen=True)
class FrameAuditEntry:
    frame: FrozenFrameRef
    receipts: list[Receipt]


def build_frame_audit(database: sqlite3.Connection, take_id: int, receipts: list[Receipt]) -> list[FrameAuditEntry]:
    frames = {
        row['frame_id']: FrameAuditEntry(FrozenFrameRef(**dict(row)), [])
        for row in list_frozen_in_order(database, take_id)
    }
    for receipt in sorted(receipts, key=lambda item: item.receipt_id):
        entry = frames.get(receipt.frame.frame_id)
        if entry is None or entry.frame != receipt.frame:
            raise RuntimeError('receipt does not agree with the frozen frame in the audit')
        entry.receipts.append(receipt)
    return [entry for entry in frames.values() if entry.receipts]
