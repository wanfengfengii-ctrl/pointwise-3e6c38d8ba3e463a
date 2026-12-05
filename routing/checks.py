from graphlib import CycleError, TopologicalSorter

from routing.buses import Bus, SeatRoute
from routing.sources import SeatBinding, Source, required_source_ids
from routing.storage import BusinessError


class RouteValidationError(BusinessError):
    def __init__(self, message: str):
        super().__init__('invalid', message)


def order_buses(buses: tuple[Bus, ...]) -> tuple[str, ...]:
    dependencies = {
        bus.id: tuple(link.ref for link in bus.inputs if link.kind == 'bus')
        for bus in buses
    }
    try:
        return tuple(TopologicalSorter(dependencies).static_order())
    except CycleError as error:
        raise RouteValidationError('the bus graph contains a cycle') from error


def _upstream_buses(output: str, buses: dict[str, Bus]) -> set[str]:
    pending = [output]
    reached = set()
    while pending:
        bus_id = pending.pop()
        if bus_id in reached:
            continue
        reached.add(bus_id)
        pending.extend(link.ref for link in buses[bus_id].inputs if link.kind == 'bus')
    return reached


def validate_route(
    sources: tuple[Source, ...],
    buses: tuple[Bus, ...],
    bindings: tuple[SeatBinding, ...],
    seats: tuple[SeatRoute, ...],
) -> tuple[str, ...]:
    source_ids = set(required_source_ids(sources))
    by_bus = {bus.id: bus for bus in buses}
    for binding in bindings:
        if binding.source not in source_ids:
            raise RouteValidationError(f'seat {binding.id!r} names an unknown source')
    for bus in buses:
        for link in bus.inputs:
            targets = source_ids if link.kind == 'source' else by_bus
            if link.ref not in targets:
                raise RouteValidationError(f'bus {bus.id!r} names unknown {link.kind} {link.ref!r}')
    order = order_buses(buses)
    for seat in seats:
        if seat.output_bus not in by_bus or seat.cue_bus not in by_bus:
            raise RouteValidationError(f'seat {seat.id!r} names an unknown bus')
        if seat.cue_bus not in _upstream_buses(seat.output_bus, by_bus):
            raise RouteValidationError(f'cue cannot reach the output for seat {seat.id!r}')
    return order
