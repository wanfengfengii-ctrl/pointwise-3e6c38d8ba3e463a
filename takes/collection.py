from collections.abc import Mapping
from dataclasses import dataclass

from routing.storage import BusinessError


@dataclass(frozen=True)
class CollectionProgress:
    take_id: int
    frame_id: int
    revision_id: int
    received_sources: tuple[str, ...]
    missing_sources: tuple[str, ...]
    ready: bool


def accept_source_sample(
    required: tuple[str, ...], samples: dict[str, int], source: str, sample: int,
) -> None:
    if not isinstance(source, str) or source not in required:
        raise BusinessError('invalid', 'source is not in the frame route')
    if type(sample) is not int:
        raise BusinessError('invalid', 'a dry sample must be an integer')
    samples[source] = sample


def missing_sources(required: tuple[str, ...], samples: Mapping[str, int]) -> tuple[str, ...]:
    return tuple(source for source in required if source not in samples)
