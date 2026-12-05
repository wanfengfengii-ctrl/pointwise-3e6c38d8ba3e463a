from collections import defaultdict
from dataclasses import dataclass

from monitor.receipts import Receipt
from review.frame_audit import FrameAuditEntry


@dataclass(frozen=True)
class SeatHistory:
    seat: str
    receipts: list[Receipt]


def build_seat_history(frames: list[FrameAuditEntry]) -> list[SeatHistory]:
    histories = defaultdict(list)
    for frame in frames:
        for receipt in frame.receipts:
            histories[receipt.seat].append(receipt)
    return [SeatHistory(seat, histories[seat]) for seat in sorted(histories)]
