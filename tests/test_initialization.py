from contextlib import closing

from routing.storage import open_database, write_transaction
from tests.support import HTTPTestCase, route, serve


class InitializationTest(HTTPTestCase):
    def test_reinitialize_repairs_only_missing_builtin_registration(self):
        original = self.ok(self.client.get('/routes'))
        builtin = original['builtin_revisions']
        self.assertEqual(original['current_revision_id'], builtin['duplex'])
        edited = route()
        edited['sources'][0]['label'] = '直播室 A'
        edited['buses'][0]['inputs'].append({'kind': 'source', 'ref': 'A'})
        revision = self.publish(edited)
        take = self.open_take(revision)
        frame = self.freeze_samples(take, 20, 25, 10)
        receipt = self.actual(take, 20, 'A')
        self.assertEqual(receipt['sample'], 60)
        self.assertEqual(receipt['frame'], frame)
        snapshot = self.finish(take)
        pinned = self.open_take(builtin['duplex'])

        with closing(open_database(self.database_path)) as database:
            with write_transaction(database):
                database.execute('DELETE FROM builtin_routes WHERE key = ?', ('foldback',))
                count_before = database.execute('SELECT COUNT(*) FROM route_revisions').fetchone()[0]
        missing = self.ok(self.client.get('/routes'))['builtin_revisions']
        self.assertEqual(missing, {'duplex': builtin['duplex']})

        with serve(self.database_path) as restarted:
            state = self.ok(restarted.get('/routes'))
            self.assertEqual(state['builtin_revisions'], builtin)
            self.assertEqual(state['current_revision_id'], revision)
            self.assertEqual(self.ok(restarted.get(f'/routes/{revision}'))['route'], edited)
            self.assertEqual(self.ok(restarted.get(f"/routes/{builtin['duplex']}"))['route'], route())
            old = self.ok(restarted.post('/audition', {'revision_id': builtin['duplex'], 'samples': {'A': 25, 'B': 10}}))
            changed = self.ok(restarted.post('/audition', {'revision_id': revision, 'samples': {'A': 25, 'B': 10}}))
            self.assertEqual((old['outputs']['A'], changed['outputs']['A']), (35, 60))
            same_receipt = self.ok(restarted.get(f"/receipt_get/{receipt['receipt_id']}"))['receipt']
            self.assertEqual(same_receipt, receipt)
            self.assertEqual(self.ok(restarted.post('/finish_take', {'take_id': take})), snapshot)
            progress = self.ok(restarted.post('/frame_submit', {
                'take_id': pinned, 'frame_id': 1, 'source': 'A', 'sample': 25,
            }))
            self.assertEqual(progress['revision_id'], builtin['duplex'])
        with serve(self.database_path) as restarted_again:
            self.assertEqual(self.ok(restarted_again.get('/routes')), state)
        with closing(open_database(self.database_path)) as database:
            count_after = database.execute('SELECT COUNT(*) FROM route_revisions').fetchone()[0]
            self.assertEqual(count_after, count_before)
