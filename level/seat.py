"""Seat workbench side of a level check.

Each seat runs its own service and its own SQLite library.  It installs the
complete offer material handed over by the mixer, then issues its local
original receipt when the seat's claim is allowed by the published policy.
For fixed/coordinated checks the later seat presents the first seat's
original receipt and can claim the equal-loudness candidate while offline.
"""

import json
import sqlite3

from level.checks import POLICY_KINDS, validate_original_receipt
from routing.storage import BusinessError, positive_id, write_transaction
from routing.sources import text_name


def _validate_offer_shape(offer: object, configured_seat: str | None) -> None:
    if not isinstance(offer, dict):
        raise BusinessError('invalid', 'offer must be the complete offer object returned by /level_checks')
    check_id = offer.get('check_id')
    if type(check_id) is not int or check_id <= 0:
        raise BusinessError('invalid', 'offer.check_id must be a positive integer')
    frame = offer.get('frame')
    frame_fields = ('take_id', 'frame_id', 'revision_id', 'sequence')
    if not isinstance(frame, dict) or any(
        type(frame.get(key)) is not int or frame[key] <= 0 for key in frame_fields
    ):
        raise BusinessError('invalid', 'offer.frame must carry the frozen provenance fields')
    seats = offer.get('seats')
    if not isinstance(seats, list) or len(seats) != 2 or any(
        not isinstance(seat, str) or not seat for seat in seats
    ) or len(set(seats)) != 2:
        raise BusinessError('invalid', 'offer.seats must be exactly two distinct seat ids')
    if configured_seat is not None and configured_seat not in seats:
        raise BusinessError('conflict', 'this workbench --level-seat is not bound to the offered check')

    candidates = offer.get('candidates')
    if not isinstance(candidates, dict) or set(candidates.keys()) != set(seats):
        raise BusinessError('invalid', 'offer.candidates must be keyed by the two seat ids')
    for seat in seats:
        rows = candidates[seat]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 2:
            raise BusinessError('invalid', f'offer candidates for seat {seat!r} must list 1 to 2 items')
        seen = set()
        for row in rows:
            if not isinstance(row, dict):
                raise BusinessError('invalid', 'offer candidate must be an object')
            candidate_id = row.get('id')
            if not isinstance(candidate_id, str) or not candidate_id or candidate_id in seen:
                raise BusinessError('invalid', 'offer candidate ids must be nonempty and seat-unique')
            seen.add(candidate_id)
            if row.get('mode') not in ('normal', 'no_self'):
                raise BusinessError('invalid', 'offer candidate mode is invalid')
            cue, sample = row.get('cue'), row.get('sample')
            if type(cue) is not int or not -128 <= cue <= 127:
                raise BusinessError('invalid', 'offer candidate cue is outside [-128, 127]')
            if type(sample) is not int or not -128 <= sample <= 127:
                raise BusinessError('invalid', 'offer candidate sample is outside [-128, 127]')
            if type(row.get('eligible')) is not bool:
                raise BusinessError('invalid', 'offer candidate eligibility flag is missing')

    policy = offer.get('policy')
    if not isinstance(policy, dict) or policy.get('kind') not in POLICY_KINDS:
        raise BusinessError('invalid', 'offer.policy.kind must be independent, fixed or coordinated')
    if policy['kind'] == 'fixed':
        if policy.get('first_seat') not in seats:
            raise BusinessError('invalid', 'fixed policy must name a seat in the offer')


def install_offer(database: sqlite3.Connection, body: dict, server) -> tuple[int, dict]:
    offer = body.get('offer')
    seat = getattr(server, 'level_seat', None)
    if not isinstance(seat, str) or not seat:
        raise BusinessError('invalid', 'this workbench is not configured with --level-seat')
    _validate_offer_shape(offer, seat)
    check_id = offer['check_id']

    with write_transaction(database):
        existing = database.execute(
            'SELECT offer_json FROM level_offers WHERE check_id = ?', (check_id,),
        ).fetchone()
        if existing is not None:
            if json.loads(existing['offer_json']) != offer:
                raise BusinessError('conflict', 'the check is already installed with different offer material')
            return 200, {'check_id': check_id, 'seat': seat}
        database.execute(
            'INSERT INTO level_offers (check_id, seat, offer_json) VALUES (?, ?, ?)',
            (check_id, seat, json.dumps(offer, ensure_ascii=False)),
        )
    return 200, {'check_id': check_id, 'seat': seat}


def _next_local_receipt_id(database: sqlite3.Connection) -> int:
    row = database.execute('SELECT COALESCE(MAX(receipt_id), 0) + 1 FROM level_claims').fetchone()
    return int(row[0])


def level_listen(database: sqlite3.Connection, body: dict, server) -> tuple[int, dict]:
    check_id = positive_id(body.get('check_id'), 'check_id')
    try:
        candidate_id = text_name(body.get('candidate_id'), 'candidate_id')
    except ValueError as error:
        raise BusinessError('invalid', str(error)) from error

    has_first = 'first_receipt' in body and body.get('first_receipt') is not None
    first_receipt = body.get('first_receipt') if has_first else None
    if has_first and not isinstance(first_receipt, dict):
        raise BusinessError('invalid', 'first_receipt must be a complete original receipt object')

    seat = getattr(server, 'level_seat', None)
    if not isinstance(seat, str) or not seat:
        raise BusinessError('invalid', 'this workbench is not configured with --level-seat')

    with write_transaction(database):
        offer_row = database.execute(
            'SELECT offer_json FROM level_offers WHERE check_id = ?', (check_id,),
        ).fetchone()
        if offer_row is None:
            raise BusinessError('not_found', 'the check offer is not installed in this seat library')
        offer = json.loads(offer_row['offer_json'])
        if seat not in offer['seats']:
            raise BusinessError('conflict', 'this workbench seat is not bound to the installed check')

        candidate = next(
            (item for item in offer['candidates'][seat] if item['id'] == candidate_id),
            None,
        )
        if candidate is None:
            raise BusinessError('not_found', 'candidate id is not listed for this seat in the installed check')
        if not candidate.get('eligible'):
            raise BusinessError(
                'conflict', 'the candidate is listed but not claimable: it has no equal-loudness counterpart',
            )

        claim = database.execute(
            'SELECT receipt_json FROM level_claims WHERE check_id = ? AND seat = ?',
            (check_id, seat),
        ).fetchone()
        if claim is not None:
            stored_receipt = json.loads(claim['receipt_json'])
            if stored_receipt['candidate_id'] != candidate_id:
                raise BusinessError('conflict', 'this seat has already claimed a different candidate for the check')
            # Same number and same parameters replay the original business result.
            return 201, {'receipt': stored_receipt}

        policy = offer.get('policy') or {}
        kind = policy.get('kind')
        peer_receipt: dict | None = None

        if kind == 'fixed':
            first_seat = policy['first_seat']
            if seat != first_seat:
                if first_receipt is None:
                    raise BusinessError(
                        'waiting',
                        'the fixed first-seat original receipt is required before this seat can claim',
                        http_status=202, missing=['first_receipt'],
                    )
                peer_receipt = validate_original_receipt(
                    offer, check_id, first_receipt,
                    expected_seat=first_seat, expected_sample=candidate['sample'],
                )
        elif kind == 'coordinated':
            if first_receipt is not None:
                other_seat = next(item for item in offer['seats'] if item != seat)
                peer_receipt = validate_original_receipt(
                    offer, check_id, first_receipt,
                    expected_seat=other_seat, expected_sample=candidate['sample'],
                )
            # Without a first receipt this seat acts as the first claimant;
            # the --level-peer deployment keeps the two workbenches in contact.
        else:  # independent: each seat chooses any eligible item on its own
            if first_receipt is not None:
                other_seat = next(item for item in offer['seats'] if item != seat)
                peer_receipt = validate_original_receipt(
                    offer, check_id, first_receipt,
                    expected_seat=other_seat, expected_sample=candidate['sample'],
                )

        receipt_id = _next_local_receipt_id(database)
        receipt = {
            'receipt_id': receipt_id,
            'check_id': check_id,
            'seat': seat,
            'candidate_id': candidate_id,
            'mode': candidate['mode'],
            'cue': candidate['cue'],
            'sample': candidate['sample'],
            'frame': offer['frame'],
        }
        database.execute('''
            INSERT INTO level_claims
                (local_id, check_id, seat, candidate_id, receipt_id, receipt_json,
                 request_json, peer_receipt_json)
            VALUES (NULL, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            check_id, seat, candidate_id, receipt_id,
            json.dumps(receipt, ensure_ascii=False),
            json.dumps({'check_id': check_id, 'candidate_id': candidate_id}, ensure_ascii=False),
            json.dumps(peer_receipt, ensure_ascii=False) if peer_receipt is not None else None,
        ))
        return 201, {'receipt': receipt}
