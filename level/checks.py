"""Mixer-side equal-loudness checks: opening, receipt verification and query."""

from dataclasses import asdict
import json
import sqlite3

from mix.cues import validate_cue_sample
from mix.monitor_modes import MonitorMode, render_monitor_sample
from routing.revisions import get_route_revision
from routing.storage import BusinessError, positive_id, write_transaction
from routing.sources import text_name
from takes.freeze import get_frozen_frame_ref
from takes.sessions import get_take


RECEIPT_KEYS = (
    'receipt_id', 'check_id', 'seat', 'candidate_id',
    'mode', 'cue', 'sample', 'frame',
)
POLICY_KINDS = ('independent', 'fixed', 'coordinated')


def _parse_candidate_list(value, seat: str) -> list[dict]:
    if not isinstance(value, list) or not 1 <= len(value) <= 2:
        raise BusinessError('invalid', f'candidates for seat {seat!r} must be an array of 1 to 2 items')
    items: list[dict] = []
    seen: set[str] = set()
    for row in value:
        if not isinstance(row, dict):
            raise BusinessError('invalid', f'candidate for seat {seat!r} must be an object')
        try:
            candidate_id = text_name(row.get('id'), 'candidate id')
        except ValueError as error:
            raise BusinessError('invalid', str(error)) from error
        if candidate_id in seen:
            raise BusinessError('invalid', f'duplicate candidate id {candidate_id!r} for seat {seat!r}')
        seen.add(candidate_id)
        try:
            mode = MonitorMode(row.get('mode'))
        except ValueError as error:
            raise BusinessError('invalid', 'candidate mode must be normal or no_self') from error
        cue = validate_cue_sample(row.get('cue'))
        items.append({'id': candidate_id, 'mode': mode.value, 'cue': cue})
    return items


def _frame_dict(frame) -> dict:
    return asdict(frame)


def validate_original_receipt(
    offer: dict,
    check_id: int,
    receipt: object,
    *,
    expected_seat: str | None = None,
    expected_sample: int | None = None,
) -> dict:
    """Verify a transferred original receipt against the canonical offer.

    Raises ``BusinessError('conflict')`` for cross-order mixing, altered
    documents, wrong seat binding or disqualified candidates.  Returns the
    validated receipt object.
    """
    if not isinstance(receipt, dict):
        raise BusinessError('conflict', 'the original receipt must be a JSON object')
    missing = [key for key in RECEIPT_KEYS if key not in receipt]
    if missing:
        raise BusinessError('conflict', 'the original receipt is incomplete: ' + ', '.join(missing))

    receipt_id = receipt['receipt_id']
    if type(receipt_id) is not int or receipt_id <= 0:
        raise BusinessError('conflict', 'receipt_id must be a positive local listen number')
    if receipt['check_id'] != check_id:
        raise BusinessError('conflict', 'the receipt belongs to another check (cross-order)')

    seat = receipt['seat']
    if not isinstance(seat, str) or seat not in offer['seats']:
        raise BusinessError('conflict', 'the receipt seat is not bound to this check')
    if expected_seat is not None and seat != expected_seat:
        raise BusinessError('conflict', 'the receipt is from the wrong seat')

    frame = receipt['frame']
    canonical_frame = offer['frame']
    frame_fields = ('take_id', 'frame_id', 'revision_id', 'sequence')
    if not isinstance(frame, dict) or any(
        type(frame.get(key)) is not int for key in frame_fields
    ) or frame != canonical_frame:
        raise BusinessError('conflict', 'the receipt frozen frame does not match the check provenance')

    mode = receipt['mode']
    if mode not in ('normal', 'no_self'):
        raise BusinessError('conflict', 'the receipt mode is invalid')
    cue = receipt['cue']
    sample = receipt['sample']
    if type(cue) is not int or not -128 <= cue <= 127:
        raise BusinessError('conflict', 'the receipt cue is outside [-128, 127]')
    if type(sample) is not int or not -128 <= sample <= 127:
        raise BusinessError('conflict', 'the receipt sample is outside [-128, 127]')

    candidate_id = receipt['candidate_id']
    if not isinstance(candidate_id, str) or not candidate_id:
        raise BusinessError('conflict', 'the receipt candidate id is invalid')

    canonical = next(
        (candidate for candidate in offer['candidates'][seat] if candidate.get('id') == candidate_id),
        None,
    )
    if canonical is None:
        raise BusinessError('conflict', 'the receipt candidate is not part of the installed check')
    if not canonical.get('eligible'):
        raise BusinessError('conflict', 'the receipt references a disqualified isolated candidate')
    if (canonical['mode'], canonical['cue'], canonical['sample']) != (mode, cue, sample):
        raise BusinessError('conflict', 'the receipt disagrees with the checked candidate material (altered)')
    if expected_sample is not None and sample != expected_sample:
        raise BusinessError('conflict', 'the first receipt is not an equal-loudness choice for this candidate')
    return receipt


def open_level_check(database: sqlite3.Connection, body: dict) -> tuple[int, dict]:
    check_id = positive_id(body.get('check_id'), 'check_id')
    take_id = positive_id(body.get('take_id'), 'take_id')
    frame_id = positive_id(body.get('frame_id'), 'frame_id')
    raw_candidates = body.get('candidates')
    if not isinstance(raw_candidates, dict):
        raise BusinessError('invalid', 'candidates must be an object keyed by the two seat ids')

    with write_transaction(database):
        get_take(database, take_id)  # unknown session -> 404
        frame = get_frozen_frame_ref(database, take_id, frame_id)
        if frame is None:
            raise BusinessError(
                'waiting', 'the frame has not been frozen yet',
                http_status=202, missing=['frame_frozen'],
            )
        revision = get_route_revision(database, frame.revision_id)
        seat_ids = tuple(seat.id for seat in revision.seats)
        if len(seat_ids) != 2 or set(raw_candidates.keys()) != set(seat_ids):
            raise BusinessError('invalid', 'candidates keys must be exactly the two frozen-route seat ids')

        parsed = {seat: _parse_candidate_list(raw_candidates[seat], seat) for seat in seat_ids}

        rendered: dict[str, list[dict]] = {}
        for seat in seat_ids:
            rendered[seat] = []
            for candidate in parsed[seat]:
                delivered = render_monitor_sample(
                    database, frame, seat, MonitorMode(candidate['mode']), candidate['cue'],
                )
                rendered[seat].append({**candidate, 'sample': delivered.sample})

        value_sets = {seat: {candidate['sample'] for candidate in rendered[seat]} for seat in seat_ids}
        common_values = set.intersection(*value_sets.values())
        if not common_values:
            raise BusinessError('conflict', 'no compatible equal-loudness combination exists for the frozen frame')

        eligible = {
            seat: [
                {'id': candidate['id'], 'mode': candidate['mode'],
                 'cue': candidate['cue'], 'sample': candidate['sample']}
                for candidate in rendered[seat]
                if candidate['sample'] in common_values
            ]
            for seat in seat_ids
        }
        candidates_material = {
            seat: [
                {
                    'id': candidate['id'],
                    'mode': candidate['mode'],
                    'cue': candidate['cue'],
                    'sample': candidate['sample'],
                    'eligible': candidate['sample'] in common_values,
                }
                for candidate in rendered[seat]
            ]
            for seat in seat_ids
        }

        if len(common_values) == 1:
            # Every claimable choice on either seat lands on the same final
            # sample, so arbitrary pairing is equal-loudness and the seats can
            # each choose once without any contact.
            policy = {'kind': 'independent'}
        else:
            # Several loudness groups exist; cross-group pairing would be a
            # forbidden cross combination.  Publish a fixed first-seat rule;
            # the first seat may pick any candidate that has a counterpart.
            policy = {'kind': 'fixed', 'first_seat': seat_ids[0]}

        frame_payload = _frame_dict(frame)
        offer = {
            'check_id': check_id,
            'frame': frame_payload,
            'seats': list(seat_ids),
            'candidates': candidates_material,
            'eligible': eligible,
            'policy': policy,
        }
        result = {
            'check_id': check_id,
            'frame': frame_payload,
            'offer': offer,
            'eligible': eligible,
            'policy': policy,
        }
        request_fingerprint = {
            'check_id': check_id,
            'take_id': take_id,
            'frame_id': frame_id,
            'candidates': {
                seat: [
                    {'id': candidate['id'], 'mode': candidate['mode'], 'cue': candidate['cue']}
                    for candidate in parsed[seat]
                ]
                for seat in seat_ids
            },
        }

        existing = database.execute(
            'SELECT request_json, response_json FROM level_checks WHERE check_id = ?',
            (check_id,),
        ).fetchone()
        if existing is not None:
            if json.loads(existing['request_json']) != request_fingerprint:
                raise BusinessError('conflict', 'check_id was already opened with different parameters')
            return 201, json.loads(existing['response_json'])

        occupant = database.execute(
            'SELECT check_id FROM level_checks WHERE take_id = ? AND frame_id = ?',
            (take_id, frame_id),
        ).fetchone()
        if occupant is not None:
            raise BusinessError('conflict', 'the frozen frame already has another level check')

        database.execute('''
            INSERT INTO level_checks
                (check_id, take_id, frame_id, revision_id, sequence,
                 policy_kind, first_seat, request_json, offer_json, response_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            check_id, take_id, frame_id, frame.revision_id, frame.sequence,
            policy['kind'], policy.get('first_seat'),
            json.dumps(request_fingerprint, ensure_ascii=False),
            json.dumps(offer, ensure_ascii=False),
            json.dumps(result, ensure_ascii=False),
        ))
        return 201, result


def return_level_receipt(database: sqlite3.Connection, body: dict) -> tuple[int, dict]:
    check_id = positive_id(body.get('check_id'), 'check_id')
    receipt = body.get('receipt')
    if not isinstance(receipt, dict):
        raise BusinessError('invalid', 'receipt must be a complete original receipt object')

    with write_transaction(database):
        row = database.execute(
            'SELECT offer_json FROM level_checks WHERE check_id = ?', (check_id,),
        ).fetchone()
        if row is None:
            raise BusinessError('not_found', 'level check does not exist')
        offer = json.loads(row['offer_json'])
        validate_original_receipt(offer, check_id, receipt)
        seat = receipt['seat']
        ack = {'check_id': check_id, 'seat': seat}

        existing = database.execute(
            'SELECT receipt_json, ack_json FROM level_returns WHERE check_id = ? AND seat = ?',
            (check_id, seat),
        ).fetchone()
        if existing is not None:
            if json.loads(existing['receipt_json']) != receipt:
                raise BusinessError(
                    'conflict', 'a different original receipt was already verified for this seat',
                )
            return 200, json.loads(existing['ack_json'])

        database.execute('''
            INSERT INTO level_returns (check_id, seat, receipt_json, ack_json)
            VALUES (?, ?, ?, ?)
        ''', (check_id, seat, json.dumps(receipt, ensure_ascii=False), json.dumps(ack)))
        return 200, ack


def get_level_check(database: sqlite3.Connection, check_id: int) -> tuple[int, dict]:
    positive_id(check_id, 'check_id')
    row = database.execute(
        'SELECT offer_json FROM level_checks WHERE check_id = ?', (check_id,),
    ).fetchone()
    if row is None:
        raise BusinessError('not_found', 'level check does not exist')
    offer = json.loads(row['offer_json'])

    receipts: dict[str, dict] = {}
    for returned in database.execute(
        'SELECT seat, receipt_json FROM level_returns WHERE check_id = ? ORDER BY rowid',
        (check_id,),
    ):
        receipts[returned['seat']] = json.loads(returned['receipt_json'])

    missing_seats = [seat for seat in offer['seats'] if seat not in receipts]
    status = 200 if not missing_seats else 202
    return status, {
        'check_id': check_id,
        'frame': offer['frame'],
        'receipts': receipts,
        'missing_seats': missing_seats,
    }
