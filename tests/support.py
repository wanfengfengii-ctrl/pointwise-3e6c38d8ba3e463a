from contextlib import contextmanager
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from monitor.http_service import create_server


FIXTURES = Path(__file__).resolve().parents[1] / 'fixtures'


def fixture(name):
    with (FIXTURES / name).open(encoding='utf-8') as source:
        return json.load(source)


def route(key='duplex', cue_bus=None):
    document = fixture('routes.json')[key]
    if cue_bus is not None:
        for seat in document['seats']:
            seat['cue_bus'] = cue_bus
    return document


class Client:
    def __init__(self, port):
        self.port = port

    def send(self, method, path, body=None):
        connection = HTTPConnection('127.0.0.1', self.port, timeout=5)
        headers = {} if body is None else {'Content-Type': 'application/json'}
        try:
            connection.request(method, path, body, headers)
            with connection.getresponse() as response:
                return response.status, json.load(response)
        finally:
            connection.close()

    def get(self, path):
        return self.send('GET', path)

    def post(self, path, document):
        return self.send('POST', path, json.dumps(document))


@contextmanager
def serve(path):
    with create_server(path) as server:
        worker = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
        worker.start()
        try:
            yield Client(server.server_port)
        finally:
            server.shutdown()
            worker.join()


class HTTPTestCase(unittest.TestCase):
    def setUp(self):
        scratch = self.enterContext(TemporaryDirectory())
        self.database_path = Path(scratch) / 'rehearsal.sqlite3'
        self.client = self.enterContext(serve(self.database_path))

    def ok(self, result, status=200):
        actual_status, data = result
        self.assertEqual(actual_status, status, data)
        self.assertEqual(data['status'], 'ok')
        return data

    def problem(self, result, status, code):
        actual_status, data = result
        self.assertEqual(actual_status, status, data)
        self.assertEqual(data['status'], code)
        self.assertNotIn('receipt', data)
        return data

    def publish(self, document=None):
        payload = route() if document is None else document
        return self.ok(self.client.post('/route_save', payload), 201)['revision_id']

    def open_take(self, revision):
        fields = self.ok(self.client.post('/open_take', {'revision_id': revision}), 201)
        self.assertEqual(fields['revision_id'], revision)
        return fields['take_id']

    def submit(self, take, frame, source, sample):
        return self.client.post('/frame_submit', {
            'take_id': take, 'frame_id': frame, 'source': source, 'sample': sample,
        })

    def freeze(self, take, frame):
        return self.client.post('/frame_freeze', {'take_id': take, 'frame_id': frame})

    def freeze_samples(self, take, frame, value_a, value_b):
        self.ok(self.submit(take, frame, 'A', value_a))
        self.ok(self.submit(take, frame, 'B', value_b))
        return self.ok(self.freeze(take, frame))['frame']

    def listen(self, take, frame, seat, mode='normal', cue=0):
        return self.client.post('/monitor_get', {
            'take_id': take, 'frame_id': frame, 'seat': seat, 'mode': mode, 'cue': cue,
        })

    def actual(self, take, frame, seat, mode='normal', cue=0):
        return self.ok(self.listen(take, frame, seat, mode, cue), 201)['receipt']

    def replay(self, receipt_id):
        return self.ok(self.client.get(f'/receipt_get/{receipt_id}'))['receipt']

    def finish(self, take):
        return self.ok(self.client.post('/finish_take', {'take_id': take}))

    def audition(self, revision, samples):
        return self.client.post('/audition', {'revision_id': revision, 'samples': samples})
