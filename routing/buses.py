from dataclasses import dataclass

from routing.sources import check_unique, object_rows, text_name


@dataclass(frozen=True)
class BusInput:
    kind: str
    ref: str


@dataclass(frozen=True)
class Bus:
    id: str
    inputs: tuple[BusInput, ...]


@dataclass(frozen=True)
class SeatRoute:
    id: str
    output_bus: str
    cue_bus: str


def _parse_input(row: dict) -> BusInput:
    kind = row.get('kind')
    if kind not in ('source', 'bus'):
        raise ValueError('bus input kind must be source or bus')
    return BusInput(kind, text_name(row.get('ref'), 'bus input reference'))


def parse_buses(value) -> tuple[Bus, ...]:
    buses = []
    for row in object_rows(value, 'buses'):
        name = text_name(row.get('id'), 'bus id')
        inputs = tuple(_parse_input(link) for link in object_rows(row.get('inputs'), 'bus inputs'))
        buses.append(Bus(name, inputs))
    check_unique((bus.id for bus in buses), 'bus')
    return tuple(buses)


def parse_seat_routes(value) -> tuple[SeatRoute, ...]:
    return tuple(
        SeatRoute(
            text_name(row.get('id'), 'seat id'),
            text_name(row.get('output_bus'), 'output bus'),
            text_name(row.get('cue_bus'), 'cue bus'),
        )
        for row in object_rows(value, 'seats')
    )
