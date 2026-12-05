from dataclasses import dataclass
import sqlite3

from mix.monitor_modes import render_monitor_sample
from monitor.receipts import Receipt, issue_receipt
from monitor.requests import parse_monitor_request
from monitor.seats import resolve_monitor_seat
from routing.storage import BusinessError, write_transaction
from takes.freeze import get_frozen_frame_ref
from takes.sessions import get_take


@dataclass(frozen=True)
class MonitorDelivery:
    receipt: Receipt


def monitor_get(database: sqlite3.Connection, payload: dict) -> MonitorDelivery:
    request = parse_monitor_request(payload)
    with write_transaction(database):
        get_take(database, request.take_id)
        frame = get_frozen_frame_ref(database, request.take_id, request.frame_id)
        if frame is None:
            raise BusinessError('waiting', 'the frame has not been frozen')
        seat = resolve_monitor_seat(database, frame, request.seat)
        rendered = render_monitor_sample(database, frame, seat, request.mode, request.cue)
        receipt = issue_receipt(
            database, rendered.frame, seat, request.mode.value, request.cue, rendered.sample,
        )
    return MonitorDelivery(receipt)
