from tests.support import HTTPTestCase, route


class ReviewTest(HTTPTestCase):
    def test_prior_receipt_survives_next_frame(self):
        prior_revision = self.publish(route('foldback', 'outer'))
        take = self.open_take(prior_revision)
        first = self.freeze_samples(take, 20, 100, 80)
        prior = self.actual(take, 20, 'B', 'normal', -40)
        later_revision = self.publish(route('foldback', 'inner'))
        second = self.freeze_samples(take, 3, 100, 80)
        later = self.actual(take, 3, 'B', 'normal', -40)
        changed_choice = self.actual(take, 20, 'B', 'no_self', 0)
        self.assertEqual((prior['sample'], later['sample'], changed_choice['sample']), (87, 127, 127))
        self.assertEqual(prior['frame'], first)
        self.assertEqual(later['frame'], second)
        for receipt in (later, prior, changed_choice, prior):
            self.assertEqual(self.replay(receipt['receipt_id']), receipt)
        self.assertEqual(self.replay(prior['receipt_id'])['frame']['revision_id'], prior_revision)
        self.problem(self.client.get(f"/receipt_get/{changed_choice['receipt_id'] + 1}"), 404, 'not_found')

    def test_only_actual_listens(self):
        revision = self.publish()
        take = self.open_take(revision)
        self.ok(self.audition(revision, {'A': 50, 'B': 30}))
        self.ok(self.submit(take, 1, 'A', 50))
        self.problem(self.listen(take, 1, 'A'), 409, 'waiting')
        frame = self.freeze_samples(take, 2, 50, 30)
        self.freeze_samples(take, 3, 60, 20)
        receipt = self.actual(take, 2, 'A', 'no_self', 5)
        self.assertEqual(receipt['sample'], 35)
        snapshot = self.finish(take)
        self.assertEqual(snapshot['frames'], [{'frame': frame, 'receipts': [receipt]}])
        self.assertEqual(snapshot['seats'], [{'seat': 'A', 'receipts': [receipt]}])
        self.assertEqual(snapshot['receipt_cutoff'], receipt['receipt_id'])

    def test_freeze_order_is_shared_by_both_views(self):
        revision = self.publish()
        take = self.open_take(revision)
        first = self.freeze_samples(take, 20, 50, 30)
        second = self.freeze_samples(take, 3, 60, 20)
        later_frame = self.actual(take, 3, 'A')
        earlier_first_receipt = self.actual(take, 20, 'B')
        earlier_second_receipt = self.actual(take, 20, 'A', 'no_self', 5)
        snapshot = self.finish(take)
        self.assertEqual((first['sequence'], second['sequence']), (1, 2))
        self.assertEqual(snapshot['frames'], [
            {'frame': first, 'receipts': [earlier_first_receipt, earlier_second_receipt]},
            {'frame': second, 'receipts': [later_frame]},
        ])
        self.assertEqual(snapshot['seats'], [
            {'seat': 'A', 'receipts': [earlier_second_receipt, later_frame]},
            {'seat': 'B', 'receipts': [earlier_first_receipt]},
        ])
        self.assertEqual(self.finish(take), snapshot)

    def test_closeout_keeps_its_first_cutoff(self):
        take = self.open_take(self.publish())
        self.freeze_samples(take, 1, 10, 20)
        first = self.actual(take, 1, 'A')
        snapshot = self.finish(take)
        self.freeze_samples(take, 2, 20, 25)
        later = self.actual(take, 2, 'B')
        self.assertGreater(later['receipt_id'], first['receipt_id'])
        self.assertEqual(self.replay(later['receipt_id']), later)
        self.assertEqual(snapshot['receipt_cutoff'], first['receipt_id'])
        self.assertEqual(self.finish(take), snapshot)

    def test_empty_and_unknown_take(self):
        self.problem(self.client.post('/finish_take', {'take_id': 1}), 404, 'not_found')
        take = self.open_take(self.publish())
        snapshot = self.finish(take)
        self.assertEqual(snapshot, {'status': 'ok', 'take_id': take, 'receipt_cutoff': 0, 'frames': [], 'seats': []})
        self.assertEqual(self.finish(take), snapshot)
