from tests.support import HTTPTestCase, route


class MonitorTest(HTTPTestCase):
    def test_two_seats_use_own_modes(self):
        take = self.open_take(self.publish())
        frame = self.freeze_samples(take, 1, 50, 30)
        left = self.actual(take, 1, 'A', 'no_self', 5)
        right = self.actual(take, 1, 'B', 'normal', -10)
        self.assertEqual((left['sample'], right['sample']), (35, 70))
        self.assertNotEqual(left['receipt_id'], right['receipt_id'])
        self.assertEqual((left['frame'], right['frame']), (frame, frame))
        self.assertEqual((left['mode'], right['mode']), ('no_self', 'normal'))
        self.assertEqual((self.replay(left['receipt_id']), self.replay(right['receipt_id'])), (left, right))

    def test_no_self_removes_every_path_before_limit(self):
        take = self.open_take(self.publish(route('foldback')))
        frame = self.freeze_samples(take, 12, 100, 80)
        actual = self.actual(take, 12, 'A', 'no_self')
        self.assertEqual(actual['sample'], 80)
        self.assertEqual(actual['frame'], frame)
        self.assertEqual(self.replay(actual['receipt_id'])['sample'], 80)
        self.assertEqual(self.actual(take, 12, 'B')['sample'], 127)

    def test_cue_ingress_is_the_frozen_bus(self):
        take = self.open_take(self.publish(route('foldback', 'outer')))
        self.freeze_samples(take, 5, 100, 80)
        self.publish(route('foldback', 'inner'))
        self.freeze_samples(take, 6, 100, 80)
        for frame, expected in ((5, 87), (6, 127)):
            with self.subTest(frame=frame):
                receipt = self.actual(take, frame, 'B', cue=-40)
                self.assertEqual(receipt['sample'], expected)
                self.assertEqual(self.replay(receipt['receipt_id'])['sample'], expected)

    def test_invalid_choice_has_no_receipt(self):
        take = self.open_take(self.publish())
        self.freeze_samples(take, 1, 0, 0)
        invalid = [
            ('A', 'unknown', 0), ('A', 'normal', -129), ('A', 'normal', 128),
            ('absent', 'normal', 0), ('A', 'normal', True), ('A', 'normal', None),
            ('A', 'normal', 0.5), ('A', 'normal', '0'),
        ]
        for seat, mode, cue in invalid:
            with self.subTest(seat=seat, mode=mode, cue=cue):
                self.problem(self.listen(take, 1, seat, mode, cue), 400, 'invalid')
        self.problem(self.client.get('/receipt_get/1'), 404, 'not_found')
        self.assertEqual(self.finish(take)['seats'], [])

    def test_cue_bounds_are_accepted_and_preserved(self):
        take = self.open_take(self.publish())
        self.freeze_samples(take, 1, 0, 0)
        low = self.actual(take, 1, 'A', cue=-128)
        high = self.actual(take, 1, 'B', cue=127)
        self.assertEqual((low['cue'], low['sample']), (-128, -128))
        self.assertEqual((high['cue'], high['sample']), (127, 127))
        for cue in (-129, 128):
            self.problem(self.listen(take, 1, 'B', cue=cue), 400, 'invalid')
        receipts = self.finish(take)['frames'][0]['receipts']
        self.assertEqual(receipts, [low, high])

    def test_seat_eligibility_uses_frozen_revision(self):
        take = self.open_take(self.publish())
        first = self.freeze_samples(take, 1, 50, 30)
        changed = route()
        changed['seats'][1]['id'] = 'guest'
        self.publish(changed)
        second = self.freeze_samples(take, 2, 50, 30)
        self.problem(self.listen(take, 1, 'guest'), 400, 'invalid')
        self.problem(self.listen(take, 2, 'B'), 400, 'invalid')
        self.assertEqual(self.actual(take, 1, 'B')['frame'], first)
        self.assertEqual(self.actual(take, 2, 'guest')['frame'], second)
