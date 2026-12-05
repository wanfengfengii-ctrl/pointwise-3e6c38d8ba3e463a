from collections.abc import Mapping

from mix.cues import CueInput
from routing.buses import Bus


def limit_sample(sample: int) -> int:
    return max(-128, min(127, sample))


def render_buses(
    buses: tuple[Bus, ...],
    order: tuple[str, ...],
    samples: Mapping[str, int],
    cue: CueInput | None = None,
) -> dict[str, int]:
    by_id = {bus.id: bus for bus in buses}
    outputs = {}
    for bus_id in order:
        total = 0
        for link in by_id[bus_id].inputs:
            values = samples if link.kind == 'source' else outputs
            total += values[link.ref]
        if cue is not None and cue.bus_id == bus_id:
            total += cue.sample
        outputs[bus_id] = limit_sample(total)
    return outputs
