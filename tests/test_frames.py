from tests.support import HTTPTestCase, route


class FrameTest(HTTPTestCase):
    def test_missing_source_can_complete(self):
        take = self.open_take(self.publish())
        initial = self.ok(self.submit(take, 7, 'A', 50))
        self.assertEqual(initial['received_sources'], ['A'])
        self.assertEqual(initial['missing_sources'], ['B'])
        duplicate = self.ok(self.submit(take, 7, 'A', 55))
        self.assertEqual(duplicate['received_sources'], ['A'])
        self.assertFalse(duplicate['ready'])
        waiting = self.problem(self.freeze(take, 7), 409, 'waiting')
        self.assertEqual(waiting['missing_sources'], ['B'])
        self.problem(self.listen(take, 7, 'A'), 409, 'waiting')
        self.problem(self.client.get('/receipt_get/1'), 404, 'not_found')

        completed = self.ok(self.submit(take, 7, 'B', 0))
        self.assertEqual(completed['received_sources'], ['A', 'B'])
        self.assertEqual(completed['missing_sources'], [])
        self.assertTrue(completed['ready'])
        frame = self.ok(self.freeze(take, 7))['frame']
        self.assertEqual(frame['sequence'], 1)
        delivered = self.actual(take, 7, 'A')
        self.assertEqual(delivered['sample'], 55)
        self.assertEqual(self.finish(take)['frames'], [{'frame': frame, 'receipts': [delivered]}])

    def test_frozen_frame_rejects_change(self):
        revision = self.publish()
        take = self.open_take(revision)
        self.ok(self.submit(take, 8, 'A', 50))
        self.ok(self.submit(take, 8, 'B', 20))
        self.ok(self.submit(take, 8, 'B', 30))
        frame = self.ok(self.freeze(take, 8))['frame']
        self.assertEqual(frame, {'take_id': take, 'frame_id': 8, 'revision_id': revision, 'sequence': 1})
        self.problem(self.submit(take, 8, 'A', -30), 409, 'frozen')
        self.assertEqual(self.ok(self.freeze(take, 8))['frame'], frame)
        receipt = self.actual(take, 8, 'B')
        self.assertEqual(receipt['sample'], 80)
        self.assertEqual(receipt['frame'], frame)

    def test_first_valid_input_binds_route_and_late_delivery_uses_it(self):
        older = route()
        older['buses'].append({'id': 'b-only', 'inputs': [{'kind': 'source', 'ref': 'B'}]})
        older['seats'][1].update(output_bus='b-only', cue_bus='b-only')
        prior = self.publish(older)
        self.publish(route('foldback'))
        take = self.open_take(prior)
        self.assertEqual(self.ok(self.submit(take, 20, 'A', 100))['revision_id'], prior)
        self.problem(self.submit(take, 3, 'ghost', 7), 400, 'invalid')
        for sample in (None, False, 10.5, '100'):
            self.problem(self.submit(take, 3, 'A', sample), 400, 'invalid')
        unstarted = self.problem(self.freeze(take, 3), 409, 'waiting')
        self.assertEqual(unstarted['missing_sources'], ['A', 'B'])

        new = self.publish(route('foldback'))
        self.assertEqual(self.ok(self.submit(take, 20, 'B', 80))['revision_id'], prior)
        first = self.ok(self.freeze(take, 20))['frame']
        second = self.freeze_samples(take, 3, 100, 80)
        self.assertEqual((first['revision_id'], second['revision_id']), (prior, new))
        late = self.actual(take, 20, 'B')
        current = self.actual(take, 3, 'B')
        self.assertEqual((late['sample'], current['sample']), (80, 127))
        self.assertEqual((late['frame'], current['frame']), (first, second))

    def test_large_integer_dry_sources_keep_exact_cancellation(self):
        revision = self.publish()
        take = self.open_take(revision)
        large = 10 ** 90
        self.assertEqual(self.ok(self.audition(revision, {'A': large + 9, 'B': -large}))['outputs']['A'], 9)
        frame = self.freeze_samples(take, 1, large + 9, -large)
        self.assertEqual(self.actual(take, 1, 'B')['sample'], 9)
        self.assertEqual(self.actual(take, 1, 'B', 'no_self')['sample'], 127)
        self.assertEqual(self.actual(take, 1, 'A', 'no_self')['frame'], frame)
