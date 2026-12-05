from dataclasses import dataclass


@dataclass(frozen=True)
class Source:
    id: str
    label: str


@dataclass(frozen=True)
class SeatBinding:
    id: str
    source: str


def text_name(value, field: str) -> str:
    if not isinstance(value, str) or not value or value.strip() != value:
        raise ValueError(f'{field} must be nonempty text without surrounding whitespace')
    return value


def object_rows(value, field: str) -> list[dict]:
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise ValueError(f'{field} must be an array of objects')
    return value


def check_unique(names, field: str) -> None:
    seen = set()
    for name in names:
        if name in seen:
            raise ValueError(f'duplicate {field} {name!r}')
        seen.add(name)


def parse_sources(value) -> tuple[Source, ...]:
    sources = []
    for row in object_rows(value, 'sources'):
        name = text_name(row.get('id'), 'source id')
        label = text_name(row.get('label', name), 'source label')
        sources.append(Source(name, label))
    check_unique((source.id for source in sources), 'source')
    return tuple(sources)


def parse_seat_bindings(value) -> tuple[SeatBinding, ...]:
    bindings = tuple(
        SeatBinding(text_name(row.get('id'), 'seat id'), text_name(row.get('source'), 'seat source'))
        for row in object_rows(value, 'seats')
    )
    if len(bindings) != 2:
        raise ValueError('the rehearsal route requires exactly two seats')
    check_unique((seat.id for seat in bindings), 'seat')
    check_unique((seat.source for seat in bindings), 'seat source')
    return bindings


def required_source_ids(sources: tuple[Source, ...]) -> tuple[str, ...]:
    return tuple(source.id for source in sources)
