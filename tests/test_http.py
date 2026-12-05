import json

from tests.support import HTTPTestCase, fixture, route


class HttpWorkflowTest(HTTPTestCase):
    def test_sample_workday(self):
        sample = fixture('workday.json')
        supplied = sample['samples']
        first_config, second_config = sample['frames']
        first_id, second_id = first_config['frame_id'], second_config['frame_id']
        first_document = route(sample['route_key'], first_config['cue_bus'])
        first_revision = self.publish(first_document)
        self.assertEqual(self.ok(self.audition(first_revision, supplied))['outputs'], {'A': 127, 'B': 127})
        take = self.open_take(first_revision)
        first_frame = self.freeze_samples(take, first_id, supplied['A'], supplied['B'])
        choices = sample['choices']
        first = {seat: self.actual(take, first_id, seat, **choice) for seat, choice in choices.items()}

        second_document = route(sample['route_key'], second_config['cue_bus'])
        second_revision = self.publish(second_document)
        second_frame = self.freeze_samples(take, second_id, supplied['A'], supplied['B'])
        second = {seat: self.actual(take, second_id, seat, **choice) for seat, choice in choices.items()}
        self.assertEqual(first_frame, {'take_id': take, 'frame_id': first_id, 'revision_id': first_revision, 'sequence': 1})
        self.assertEqual(second_frame, {'take_id': take, 'frame_id': second_id, 'revision_id': second_revision, 'sequence': 2})

        expected = {'outer': {'A': 40, 'B': 87}, 'inner': {'A': 40, 'B': 127}}
        actual = {
            first_config['cue_bus']: {seat: receipt['sample'] for seat, receipt in first.items()},
            second_config['cue_bus']: {seat: receipt['sample'] for seat, receipt in second.items()},
        }
        self.assertEqual(actual, expected)
        for deliveries, frame in ((first, first_frame), (second, second_frame)):
            for seat, receipt in deliveries.items():
                self.assertEqual(receipt['frame'], frame)
                self.assertEqual(receipt['seat'], seat)
                self.assertEqual(receipt['mode'], choices[seat]['mode'])
                self.assertEqual(receipt['cue'], choices[seat]['cue'])
        ids = {receipt['receipt_id'] for pair in (first, second) for receipt in pair.values()}
        self.assertEqual(len(ids), 4)

        replayed = {seat: self.replay(receipt['receipt_id']) for seat, receipt in first.items()}
        snapshot = self.finish(take)
        self.assertEqual(snapshot['frames'], [
            {'frame': first_frame, 'receipts': list(first.values())},
            {'frame': second_frame, 'receipts': list(second.values())},
        ])
        self.assertEqual(snapshot['seats'], [
            {'seat': seat, 'receipts': [first[seat], second[seat]]} for seat in sorted(choices)
        ])
        downstream_expected = {
            'replayed': {
                seat: {'receipt_id': first[seat]['receipt_id'], 'seat': seat, **choice,
                       'sample': expected['outer'][seat], 'frame': first_frame}
                for seat, choice in choices.items()
            },
            'frame_order': [first_id, second_id],
        }
        downstream_actual = {
            'replayed': replayed,
            'frame_order': [entry['frame']['frame_id'] for entry in snapshot['frames']],
        }
        self.assertEqual(downstream_actual, downstream_expected)
        evidence = {
            'case_id': 'two_monitors.joint_delivery',
            'input': {**sample, 'routes': [first_document, second_document]},
            'expected': expected,
            'actual': actual,
            'downstream_expected': downstream_expected,
            'downstream_actual': downstream_actual,
            'code_paths': ['takes/freeze.py', 'mix/render.py', 'mix/monitor_modes.py', 'monitor/delivery.py',
                           'monitor/receipts.py', 'review/closeout.py', 'review/frame_audit.py'],
            'oracle': 'A removes both 100 paths and hears 80 - 40 = 40. B hears 127 - 40 = 87 with an outer cue and min(127, 280 - 40) = 127 with an inner cue. Original receipts keep the first freeze and closeout uses freeze order.',
        }
        print('POINTWISE_SCENARIO ' + json.dumps(evidence, ensure_ascii=True, sort_keys=True), flush=True)

    def test_malformed_body_and_unknown_operation(self):
        self.problem(self.client.send('POST', '/open_take', '{'), 400, 'invalid')
        self.problem(self.client.post('/open_take', []), 400, 'invalid')
        self.problem(self.client.post('/does-not-exist', {}), 404, 'not_found')
        self.problem(self.client.get('/does-not-exist'), 404, 'not_found')
        self.problem(self.client.get('/receipt_get/0'), 400, 'invalid')
        self.assertEqual(self.open_take(self.publish()), 1)
