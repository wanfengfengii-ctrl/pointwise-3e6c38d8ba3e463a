from tests.support import HTTPTestCase, route


class SoundcheckTest(HTTPTestCase):
    def test_limits_by_bus(self):
        revision = self.publish(route('foldback'))
        response = self.ok(self.audition(revision, {'A': 100, 'B': 80}))
        self.assertEqual(response['outputs'], {'A': 127, 'B': 127})
        self.assertEqual(response['revision_id'], revision)
        take = self.open_take(revision)
        self.assertEqual(self.finish(take)['frames'], [])
        self.problem(self.client.get('/receipt_get/1'), 404, 'not_found')

    def test_intermediate_clip_before_outer_bus(self):
        document = route('foldback')
        document['buses'][1]['inputs'].pop()
        document['buses'][2]['inputs'].append({'kind': 'source', 'ref': 'B'})
        revision = self.publish(document)
        for samples, expected in (({'A': 100, 'B': -40}, 87), ({'A': -100, 'B': 40}, -88)):
            with self.subTest(samples=samples):
                outputs = self.ok(self.audition(revision, samples))['outputs']
                self.assertEqual(outputs, {'A': expected, 'B': expected})

    def test_cycle_keeps_prior_route(self):
        original = route('foldback')
        revision = self.publish(original)
        for ref in ('inner', 'outer'):
            with self.subTest(back_edge=ref):
                cycle = route('foldback')
                cycle['buses'][1]['inputs'].append({'kind': 'bus', 'ref': ref})
                self.problem(self.client.post('/route_save', cycle), 400, 'invalid')
        listing = self.ok(self.client.get('/routes'))
        self.assertEqual(listing['current_revision_id'], revision)
        self.assertEqual(self.ok(self.client.get(f'/routes/{revision}'))['route'], original)
        self.assertEqual(self.ok(self.audition(revision, {'A': 20, 'B': 10}))['outputs'], {'A': 50, 'B': 50})
        take = self.open_take(revision)
        self.assertEqual(self.freeze_samples(take, 1, 20, 10)['revision_id'], revision)

    def test_unknown_references_and_unreachable_cue_are_rejected(self):
        revision = self.publish()
        unknown = route()
        unknown['buses'][0]['inputs'].append({'kind': 'bus', 'ref': 'absent'})
        unknown_source = route()
        unknown_source['seats'][0]['source'] = 'unregistered'
        unreachable = route()
        unreachable['buses'].append({'id': 'isolated', 'inputs': []})
        unreachable['seats'][0]['cue_bus'] = 'isolated'
        for document in (unknown, unknown_source, unreachable):
            with self.subTest(document=document):
                self.problem(self.client.post('/route_save', document), 400, 'invalid')
        self.assertEqual(self.ok(self.client.get('/routes'))['current_revision_id'], revision)

    def test_audition_requires_exact_integer_source_set_and_known_revision(self):
        revision = self.publish()
        missing = self.problem(self.audition(revision, {'A': 0}), 400, 'invalid')
        self.assertEqual(missing['missing_sources'], ['B'])
        for samples in ({'A': True, 'B': 0}, {'A': 0, 'B': None}, {'A': 0, 'B': 0, 'C': 1}):
            self.problem(self.audition(revision, samples), 400, 'invalid')
        self.problem(self.audition(revision + 100, {'A': 0, 'B': 0}), 404, 'not_found')
        self.problem(self.client.post('/open_take', {'revision_id': revision + 100}), 404, 'not_found')

    def test_empty_bus_starts_at_zero(self):
        document = route()
        document['buses'][0]['inputs'] = []
        revision = self.publish(document)
        self.assertEqual(self.ok(self.audition(revision, {'A': 45, 'B': -12}))['outputs'], {'A': 0, 'B': 0})
        take = self.open_take(revision)
        self.freeze_samples(take, 1, 45, -12)
        self.assertEqual(self.actual(take, 1, 'A', cue=-7)['sample'], -7)
