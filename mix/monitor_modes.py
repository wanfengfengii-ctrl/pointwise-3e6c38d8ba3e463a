from dataclasses import dataclass
from enum import StrEnum
import sqlite3

from mix.cues import resolve_cue_input
from mix.render import render_buses
from routing.revisions import get_route_revision
from routing.storage import BusinessError
from takes.freeze import FrozenFrameRef, get_frozen_frame


class MonitorMode(StrEnum):
    NORMAL = 'normal'
    NO_SELF = 'no_self'


@dataclass(frozen=True)
class RenderedMonitorSample:
    frame: FrozenFrameRef
    sample: int


def render_monitor_sample(
    database: sqlite3.Connection,
    frame: FrozenFrameRef,
    seat_id: str,
    mode: MonitorMode,
    cue: int,
) -> RenderedMonitorSample:
    frozen = get_frozen_frame(database, frame.take_id, frame.frame_id)
    if frozen.ref != frame:
        raise RuntimeError('frozen frame reference disagrees with its stored record')
    revision = get_route_revision(database, frozen.ref.revision_id)
    seat = next((route for route in revision.seats if route.id == seat_id), None)
    if seat is None:
        raise BusinessError('invalid', 'seat is not in the frozen route')

    samples = frozen.samples
    if mode is MonitorMode.NO_SELF:
        own_source = next(binding.source for binding in revision.bindings if binding.id == seat_id)
        samples = dict(samples)
        samples[own_source] = 0
    cue_input = resolve_cue_input(seat, cue)
    outputs = render_buses(revision.buses, revision.bus_order, samples, cue_input)
    return RenderedMonitorSample(frozen.ref, outputs[seat.output_bus])
