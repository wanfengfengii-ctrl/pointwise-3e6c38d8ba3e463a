from dataclasses import dataclass

from mix.cues import validate_cue_sample
from mix.monitor_modes import MonitorMode
from routing.sources import text_name
from routing.storage import BusinessError, positive_id


@dataclass(frozen=True)
class MonitorRequest:
    take_id: int
    frame_id: int
    seat: str
    mode: MonitorMode
    cue: int


def parse_monitor_request(payload: dict) -> MonitorRequest:
    take = positive_id(payload.get('take_id'), 'take_id')
    frame = positive_id(payload.get('frame_id'), 'frame_id')
    try:
        seat = text_name(payload.get('seat'), 'seat')
    except ValueError as error:
        raise BusinessError('invalid', str(error)) from error
    try:
        mode = MonitorMode(payload.get('mode'))
    except ValueError as error:
        raise BusinessError('invalid', 'mode must be normal or no_self') from error
    return MonitorRequest(take, frame, seat, mode, validate_cue_sample(payload.get('cue')))
