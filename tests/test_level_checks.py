import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from monitor.http_service import create_server
from tests.support import Client, route


@contextmanager
def serve_level(database_path, seat=None, peer=None):
    with create_server(database_path, 0, level_seat=seat, level_peer=peer) as server:
        worker = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
        worker.start()
        try:
            yield Client(server.server_port)
        finally:
            server.shutdown()
            worker.join()


def ok(result, status=200):
    actual, body = result
    assert actual == status, (status, actual, body)
    assert body['status'] == 'ok', body
    return body


def problem(result, status=409, code='conflict'):
    actual, body = result
    assert actual == status, (status, actual, body)
    assert body['status'] == code, body
    return body


A40 = {'id': 'a-low', 'mode': 'no_self', 'cue': -40}
A80 = {'id': 'a-high', 'mode': 'no_self', 'cue': 0}
A40_OTHER = {'id': 'a-normal', 'mode': 'normal', 'cue': -87}
B40 = {'id': 'b-low', 'mode': 'normal', 'cue': -87}
B80 = {'id': 'b-high', 'mode': 'normal', 'cue': -47}
B40_OTHER = {'id': 'b-no-self', 'mode': 'no_self', 'cue': -87}


class LevelCheckTest(unittest.TestCase):
    def setUp(self):
        self._scratch = TemporaryDirectory()
        self.root = Path(self._scratch.name)
        self.desk_db = self.root / 'desk.sqlite3'
        self.a_db = self.root / 'A.sqlite3'
        self.b_db = self.root / 'B.sqlite3'

    def tearDown(self):
        self._scratch.cleanup()

    def seed_foldback(self, desk, *frame_ids, samples=None):
        samples = samples or {'A': 100, 'B': 80}
        revision = ok(desk.post('/route_save', route('foldback', 'outer')), 201)['revision_id']
        take_id = ok(desk.post('/open_take', {'revision_id': revision}), 201)['take_id']
        frames = {}
        for frame_id in frame_ids:
            for source, sample in samples.items():
                ok(desk.post('/frame_submit', {
                    'take_id': take_id, 'frame_id': frame_id, 'source': source, 'sample': sample,
                }), 200)
            frames[frame_id] = ok(
                desk.post('/frame_freeze', {'take_id': take_id, 'frame_id': frame_id}), 200,
            )['frame']
        # Changing the workspace route after the freezes must not move the beats.
        ok(desk.post('/route_save', route('foldback', 'inner')), 201)
        return take_id, frames

    def open_check(self, desk, check_id, take_id, frame_id, left, right):
        return desk.post('/level_checks', {
            'check_id': check_id, 'take_id': take_id, 'frame_id': frame_id,
            'candidates': {'A': left, 'B': right},
        })

    def listen(self, client, check_id, candidate_id, first=None):
        body = {'check_id': check_id, 'candidate_id': candidate_id}
        if first is not None:
            body['first_receipt'] = first
        return client.post('/level_listen', body)

    def test_fixed_policy_handshake_audit_and_restart(self):
        with serve_level(self.desk_db) as desk, serve_level(self.a_db, 'A') as seat_a, \
                serve_level(self.b_db, 'B') as seat_b:
            take_id, frames = self.seed_foldback(desk, 20, 3)
            frame20, frame3 = frames[20], frames[3]

            opened = ok(self.open_check(desk, 21, take_id, 20, [A40, A80], [B40, B80]), 201)
            self.assertEqual(opened['check_id'], 21)
            self.assertEqual(opened['frame'], frame20)
            self.assertEqual(opened['policy'], {'kind': 'fixed', 'first_seat': 'A'})
            scores = {
                seat: {entry['id']: entry['sample'] for entry in options}
                for seat, options in opened['eligible'].items()
            }
            self.assertEqual(scores, {'A': {'a-low': 40, 'a-high': 80},
                                    'B': {'b-low': 40, 'b-high': 80}})
            offer = opened['offer']
            self.assertEqual(offer['policy'], opened['policy'])
            self.assertEqual(set(offer.keys()),
                             {'check_id', 'frame', 'seats', 'candidates', 'eligible', 'policy'})

            for seat_client, seat_id in ((seat_a, 'A'), (seat_b, 'B')):
                installed = ok(seat_client.post('/level_install', {'offer': offer}), 200)
                self.assertEqual(installed, {'status': 'ok', 'check_id': 21, 'seat': seat_id})
                reinstalled = ok(seat_client.post('/level_install', {'offer': offer}), 200)
                self.assertEqual(reinstalled, installed)

            # The later seat cannot claim before the designated first receipt exists.
            waiting = seat_b.post('/level_listen', {'check_id': 21, 'candidate_id': 'b-low'})
            self.assertEqual(waiting[0], 202)
            self.assertEqual(waiting[1]['status'], 'waiting')
            self.assertIn('first_receipt', waiting[1]['missing'])
            self.assertNotIn('receipt', waiting[1])

            first = ok(self.listen(seat_a, 21, 'a-low'), 201)['receipt']
            self.assertEqual(set(first.keys()),
                             {'receipt_id', 'check_id', 'seat', 'candidate_id', 'mode',
                              'cue', 'sample', 'frame'})
            self.assertEqual((first['check_id'], first['seat'], first['candidate_id'],
                             first['mode'], first['cue'], first['sample'], first['frame']),
                            (21, 'A', 'a-low', 'no_self', -40, 40, frame20))
            self.assertIsInstance(first['receipt_id'], int)
            # Lost-answer replay with same number and parameters returns the same original.
            replay = ok(self.listen(seat_a, 21, 'a-low'), 201)['receipt']
            self.assertEqual(replay, first)
            # Changing the chosen candidate after a successful claim is a parameter change.
            problem(self.listen(seat_a, 21, 'a-high'), 409, 'conflict')

            # Wrong loudness against the first receipt is refused with no slip.
            problem(self.listen(seat_b, 21, 'b-high', first), 409, 'conflict')
            # A tampered first original is refused.
            tampered = dict(first, sample=80)
            problem(self.listen(seat_b, 21, 'b-low', tampered), 409, 'conflict')

            later = ok(self.listen(seat_b, 21, 'b-low', first), 201)['receipt']
            self.assertEqual((later['seat'], later['candidate_id'], later['sample'], later['frame']),
                             ('B', 'b-low', 40, frame20))
            self.assertEqual(ok(self.listen(seat_b, 21, 'b-low', first), 201)['receipt'], later)

            # A check on another frame supplies a cross-order receipt that must be rejected.
            other = ok(self.open_check(desk, 22, take_id, 3, [A40_OTHER], [B40_OTHER]), 201)
            ok(seat_a.post('/level_install', {'offer': other['offer']}), 200)
            ok(seat_b.post('/level_install', {'offer': other['offer']}), 200)
            cross = ok(self.listen(seat_a, 22, 'a-normal'), 201)['receipt']

            ack_b = ok(desk.post('/level_return', {'check_id': 21, 'receipt': later}), 200)
            self.assertEqual(ack_b, {'status': 'ok', 'check_id': 21, 'seat': 'B'})
            pending = desk.get('/level_checks/21')
            self.assertEqual(pending[0], 202)
            self.assertEqual(pending[1]['receipts'], {'B': later})
            self.assertEqual(pending[1]['missing_seats'], ['A'])

            problem(desk.post('/level_return', {'check_id': 21, 'receipt': cross}), 409, 'conflict')
            problem(desk.post('/level_return', {'check_id': 21,
                                                'receipt': dict(later, sample=80)}), 409, 'conflict')

            ack_a = ok(desk.post('/level_return', {'check_id': 21, 'receipt': first}), 200)
            complete = ok(desk.get('/level_checks/21'), 200)
            self.assertEqual(complete['receipts'], {'A': first, 'B': later})
            self.assertEqual(complete['missing_seats'], [])
            self.assertEqual(complete['frame'], frame20)
            # Out-of-order duplicate verification is idempotent.
            self.assertEqual(
                ok(desk.post('/level_return', {'check_id': 21, 'receipt': later}), 200), ack_b)

        # Restart every workbench from its independent library files.
        with serve_level(self.desk_db) as desk2:
            restored = ok(desk2.get('/level_checks/21'), 200)
            self.assertEqual(restored, complete)
            self.assertEqual(
                ok(desk2.post('/level_return', {'check_id': 21, 'receipt': later}), 200), ack_b)
        with serve_level(self.a_db, 'A') as seat_a2, serve_level(self.b_db, 'B') as seat_b2:
            self.assertEqual(ok(self.listen(seat_a2, 21, 'a-low'), 201)['receipt'], first)
            self.assertEqual(
                ok(self.listen(seat_b2, 21, 'b-low', first), 201)['receipt'], later)
            self.assertEqual(ok(seat_a2.post('/level_install', {'offer': offer}), 200)['seat'], 'A')

    def test_independent_all_equal_keeps_identities_and_isolates(self):
        with serve_level(self.desk_db) as desk, serve_level(self.a_db, 'A') as seat_a, \
                serve_level(self.b_db, 'B') as seat_b:
            take_id, frames = self.seed_foldback(desk, 3, 9)
            frame3, frame9 = frames[3], frames[9]

            full = ok(self.open_check(desk, 30, take_id, 3, [A40, A40_OTHER], [B40, B40_OTHER]), 201)
            self.assertEqual(full['policy'], {'kind': 'independent'})
            self.assertEqual({s: {e['id']: e['sample'] for e in rows}
                             for s, rows in full['eligible'].items()},
                             {'A': {'a-low': 40, 'a-normal': 40},
                              'B': {'b-low': 40, 'b-no-self': 40}})
            for client in (seat_a, seat_b):
                ok(client.post('/level_install', {'offer': full['offer']}), 200)
            ra = ok(self.listen(seat_a, 30, 'a-normal'), 201)['receipt']
            rb = ok(self.listen(seat_b, 30, 'b-no-self'), 201)['receipt']
            self.assertEqual(ra['candidate_id'], 'a-normal')
            self.assertEqual(rb['candidate_id'], 'b-no-self')
            self.assertEqual((ra['sample'], rb['sample'], ra['frame'], rb['frame']),
                             (40, 40, frame3, frame3))
            ok(desk.post('/level_return', {'check_id': 30, 'receipt': ra}), 200)
            ok(desk.post('/level_return', {'check_id': 30, 'receipt': rb}), 200)
            final = ok(desk.get('/level_checks/30'), 200)
            self.assertEqual(final['receipts'], {'A': ra, 'B': rb})

            isolated = ok(self.open_check(desk, 31, take_id, 9, [A40, A80], [B40]), 201)
            self.assertEqual(isolated['policy'], {'kind': 'independent'})
            self.assertEqual([e['id'] for e in isolated['eligible']['A']], ['a-low'])
            self.assertEqual([e['id'] for e in isolated['eligible']['B']], ['b-low'])
            ok(seat_a.post('/level_install', {'offer': isolated['offer']}), 200)
            ok(seat_b.post('/level_install', {'offer': isolated['offer']}), 200)
            problem(self.listen(seat_a, 31, 'a-high'), 409, 'conflict')
            isolated_a = ok(self.listen(seat_a, 31, 'a-low'), 201)['receipt']
            isolated_b = ok(self.listen(seat_b, 31, 'b-low'), 201)['receipt']
            self.assertEqual((isolated_a['sample'], isolated_b['sample']), (40, 40))
            ok(desk.post('/level_return', {'check_id': 31, 'receipt': isolated_a}), 200)
            ok(desk.post('/level_return', {'check_id': 31, 'receipt': isolated_b}), 200)
            self.assertEqual(ok(desk.get('/level_checks/31'), 200)['missing_seats'], [])

    def test_open_rejection_reuse_conflicts_and_pending(self):
        with serve_level(self.desk_db) as desk, serve_level(self.a_db, 'A') as seat_a:
            take_id, frames = self.seed_foldback(desk, 11, 20)
            self.assertIn(20, frames)

            problem(self.open_check(desk, 40, take_id, 11, [A40], [B80]), 409, 'conflict')
            self.assertEqual(desk.get('/level_checks/40')[0], 404)

            # A rejected number leaves no record and may be opened with compatible params.
            opened = ok(self.open_check(desk, 40, take_id, 11, [A40], [B40]), 201)
            self.assertEqual(opened['policy'], {'kind': 'independent'})
            replay = ok(self.open_check(desk, 40, take_id, 11, [A40], [B40]), 201)
            self.assertEqual(replay, opened)
            problem(self.open_check(desk, 40, take_id, 20, [A40], [B40]), 409, 'conflict')
            problem(self.open_check(desk, 41, take_id, 11, [A40], [B40]), 409, 'conflict')

            self.assertEqual(desk.post('/level_checks', {
                'check_id': 42, 'take_id': 999999, 'frame_id': 11,
                'candidates': {'A': [A40], 'B': [B40]}})[0], 404)
            self.assertEqual(desk.get('/level_checks/999')[0], 404)

            pending = desk.post('/level_checks', {
                'check_id': 43, 'take_id': take_id, 'frame_id': 777,
                'candidates': {'A': [A40], 'B': [B40]}})
            self.assertEqual(pending[0], 202)
            self.assertIn('frame_frozen', pending[1]['missing'])

            invalid_bodies = [
                {'check_id': 44, 'take_id': take_id, 'frame_id': 11, 'candidates': [A40, B40]},
                {'check_id': 44, 'take_id': take_id, 'frame_id': 11,
                 'candidates': {'A': [A40]}},
                {'check_id': 44, 'take_id': take_id, 'frame_id': 11,
                 'candidates': {'A': [A40], 'B': []}},
                {'check_id': 44, 'take_id': take_id, 'frame_id': 11,
                 'candidates': {'A': [A40, A80, A40_OTHER], 'B': [B40]}},
                {'check_id': 44, 'take_id': take_id, 'frame_id': 11,
                 'candidates': {'A': [{'id': 'x', 'mode': 'solo', 'cue': 0}], 'B': [B40]}},
                {'check_id': 44, 'take_id': take_id, 'frame_id': 11,
                 'candidates': {'A': [{'id': 'x', 'mode': 'normal', 'cue': 128}], 'B': [B40]}},
                {'check_id': 44, 'take_id': take_id, 'frame_id': 11,
                 'candidates': {'A': [{'id': 'x', 'mode': 'normal', 'cue': True}], 'B': [B40]}},
                {'check_id': 44, 'take_id': take_id, 'frame_id': 11,
                 'candidates': {'A': [A40, dict(A40, id='a-low')], 'B': [B40]}},
            ]
            for body in invalid_bodies:
                with self.subTest(body=body):
                    self.assertEqual(desk.post('/level_checks', body)[0], 400)

            ok(seat_a.post('/level_install', {'offer': opened['offer']}), 200)
            unknown_candidate = self.listen(seat_a, 40, 'ghost')
            self.assertEqual(unknown_candidate[0], 404)
            unknown_check = seat_a.post('/level_listen', {'check_id': 4040, 'candidate_id': 'a-low'})
            self.assertEqual(unknown_check[0], 404)

    def test_coordinated_offer_allows_either_seat_first(self):
        offer = {
            'check_id': 70,
            'frame': {'take_id': 1, 'frame_id': 20, 'revision_id': 3, 'sequence': 1},
            'seats': ['A', 'B'],
            'candidates': {
                'A': [
                    {'id': 'a-low', 'mode': 'no_self', 'cue': -40, 'sample': 40, 'eligible': True},
                    {'id': 'a-high', 'mode': 'no_self', 'cue': 0, 'sample': 80, 'eligible': True},
                ],
                'B': [
                    {'id': 'b-low', 'mode': 'normal', 'cue': -87, 'sample': 40, 'eligible': True},
                    {'id': 'b-high', 'mode': 'normal', 'cue': -47, 'sample': 80, 'eligible': True},
                ],
            },
            'eligible': {
                'A': [
                    {'id': 'a-low', 'mode': 'no_self', 'cue': -40, 'sample': 40},
                    {'id': 'a-high', 'mode': 'no_self', 'cue': 0, 'sample': 80},
                ],
                'B': [
                    {'id': 'b-low', 'mode': 'normal', 'cue': -87, 'sample': 40},
                    {'id': 'b-high', 'mode': 'normal', 'cue': -47, 'sample': 80},
                ],
            },
            'policy': {'kind': 'coordinated'},
        }
        with serve_level(self.a_db, 'A') as seat_a, serve_level(self.b_db, 'B') as seat_b:
            self.assertEqual(ok(seat_a.post('/level_install', {'offer': offer}), 200)['seat'], 'A')
            self.assertEqual(ok(seat_b.post('/level_install', {'offer': offer}), 200)['seat'], 'B')
            first_a = ok(self.listen(seat_a, 70, 'a-high'), 201)['receipt']
            self.assertEqual(first_a['sample'], 80)
            # B presents A's first original and claims the matching 80 item offline.
            second_b = ok(self.listen(seat_b, 70, 'b-high', first_a), 201)['receipt']
            self.assertEqual((second_b['seat'], second_b['candidate_id'], second_b['sample']),
                             ('B', 'b-high', 80))
            mismatch = self.listen(seat_b, 70, 'b-low', first_a)
            self.assertEqual(mismatch[0], 409)

    def test_seat_endpoints_require_level_seat_binding(self):
        with serve_level(self.root / 'plain.sqlite3') as plain:
            install = plain.post('/level_install', {'offer': {'check_id': 1}})
            self.assertEqual(install[0], 400)
            listen = plain.post('/level_listen', {'check_id': 1, 'candidate_id': 'x'})
            self.assertEqual(listen[0], 400)
            # Mixer endpoints remain available on an unconfigured workbench.
            self.assertEqual(plain.get('/level_checks/1')[0], 404)


if __name__ == '__main__':
    unittest.main()
