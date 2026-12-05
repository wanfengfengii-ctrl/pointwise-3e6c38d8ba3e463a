from dataclasses import dataclass

from routing.buses import SeatRoute
from routing.storage import BusinessError


CUE_MIN = -128
CUE_MAX = 127


@dataclass(frozen=True)
class CueInput:
    bus_id: str
    sample: int


def validate_cue_sample(cue) -> int:
    if type(cue) is not int or not CUE_MIN <= cue <= CUE_MAX:
        raise BusinessError('invalid', 'cue must be an integer in [-128, 127]')
    return cue


def resolve_cue_input(seat: SeatRoute, cue: int) -> CueInput:
    return CueInput(seat.cue_bus, validate_cue_sample(cue))
