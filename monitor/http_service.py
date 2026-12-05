import argparse
from contextlib import closing
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path

from mix.audition import audition
from monitor.delivery import monitor_get
from monitor.receipts import initialize_receipts, receipt_get
from review.closeout import finish_take
from review.snapshots import initialize_snapshots
from routing.builtin_routes import initialize_builtin_routes, list_workspace_routes
from routing.revisions import get_route_revision, initialize_revisions, route_save
from routing.storage import BusinessError, open_database, positive_id, read_transaction
from takes.frames import frame_submit, initialize_frames
from takes.freeze import frame_freeze, initialize_frozen_frames
from takes.sessions import initialize_takes, open_take


MAX_BODY_BYTES = 65536
ERROR_STATUS = {'invalid': 400, 'not_found': 404, 'waiting': 409, 'frozen': 409}


def _fields(body: dict, *names: str) -> list:
    missing = [name for name in names if name not in body]
    if missing:
        raise BusinessError('invalid', 'missing fields: ' + ', '.join(missing))
    return [body[name] for name in names]


def _save_route(database, body):
    return {'revision_id': route_save(database, body).revision_id}


def _audition(database, body):
    revision_id, samples = _fields(body, 'revision_id', 'samples')
    return {'revision_id': revision_id, 'outputs': audition(database, revision_id, samples)}


def _open_take(database, body):
    take = open_take(database, *_fields(body, 'revision_id'))
    return {'take_id': take.take_id, 'revision_id': take.revision_id}


def _submit(database, body):
    fields = _fields(body, 'take_id', 'frame_id', 'source', 'sample')
    return asdict(frame_submit(database, *fields))


def _freeze(database, body):
    frame = frame_freeze(database, *_fields(body, 'take_id', 'frame_id'))
    return {'frame': asdict(frame)}


def _monitor(database, body):
    return asdict(monitor_get(database, body))


def _finish(database, body):
    return asdict(finish_take(database, *_fields(body, 'take_id')))


POST_OPERATIONS = {
    '/route_save': (201, _save_route),
    '/audition': (200, _audition),
    '/open_take': (201, _open_take),
    '/frame_submit': (200, _submit),
    '/frame_freeze': (200, _freeze),
    '/monitor_get': (201, _monitor),
    '/finish_take': (200, _finish),
}


def _parse_decimal_integer(token: str) -> int:
    digits = token.removeprefix('-')
    if len(digits) <= 1000:
        return int(token)
    # Keep large, valid dry samples exact within the HTTP body limit.
    result = 0
    for index in range(0, len(digits), 9):
        chunk = digits[index:index + 9]
        result = result * 10 ** len(chunk) + int(chunk)
    return -result if token.startswith('-') else result


def _reject_json_constant(token: str):
    raise ValueError(f'{token} is not a JSON number')


def _path_id(segment: str, field: str) -> int:
    if len(segment) > 19 or not segment.isascii() or not segment.isdecimal():
        raise BusinessError('invalid', f'invalid {field}')
    return positive_id(int(segment), field)


class RehearsalHandler(BaseHTTPRequestHandler):
    def _response(self, http_status: int, payload: dict) -> None:
        content = json.dumps(payload, allow_nan=False).encode('utf-8')
        self.send_response(http_status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_request(self, code='-', size='-'):
        # The HTTP client receives the structured status for each rehearsal operation.
        return None

    def _json_body(self) -> dict:
        if self.headers.get_content_type() != 'application/json':
            raise BusinessError('invalid', 'expected application/json')
        length = self.headers.get('Content-Length', '')
        if len(length) > 5 or not length.isascii() or not length.isdecimal():
            raise BusinessError('invalid', 'invalid JSON body length')
        count = int(length)
        if not 0 < count <= MAX_BODY_BYTES:
            raise BusinessError('invalid', 'invalid JSON body length')
        raw = self.rfile.read(count)
        try:
            body = json.loads(raw.decode('utf-8'), parse_int=_parse_decimal_integer, parse_constant=_reject_json_constant)
        except (ValueError, RecursionError) as error:
            raise BusinessError('invalid', 'malformed JSON body') from error
        if not isinstance(body, dict):
            raise BusinessError('invalid', 'expected a JSON object')
        return body

    def _path(self) -> str:
        return self.path.partition('?')[0]

    def _handle(self, operation) -> None:
        try:
            with closing(open_database(self.server.database_path)) as database:
                status, result = operation(database)
        except BusinessError as error:
            self._response(ERROR_STATUS[error.code], {
                'status': error.code, 'message': str(error), **error.details,
            })
            return
        self._response(status, {'status': 'ok', **result})

    def _post(self, database):
        entry = POST_OPERATIONS.get(self._path())
        if entry is None:
            raise BusinessError('not_found', 'unknown operation')
        status, operation = entry
        return status, operation(database, self._json_body())

    def _get(self, database):
        path = self._path()
        with read_transaction(database):
            if path == '/routes':
                return 200, list_workspace_routes(database)
            base, _, segment = path.rpartition('/')
            if base == '/routes':
                revision = get_route_revision(database, _path_id(segment, 'revision_id'))
                return 200, {'revision_id': revision.revision_id, 'route': revision.document()}
            if base == '/receipt_get':
                receipt = receipt_get(database, _path_id(segment, 'receipt_id'))
                return 200, {'receipt': asdict(receipt)}
        raise BusinessError('not_found', 'unknown operation')

    def do_POST(self):
        self._handle(self._post)

    def do_GET(self):
        self._handle(self._get)


class RehearsalServer(ThreadingHTTPServer):
    def __init__(self, database_path: str | Path, port: int):
        self.database_path = Path(database_path)
        super().__init__(('127.0.0.1', port), RehearsalHandler)


def create_server(database_path: str | Path, port: int = 0) -> RehearsalServer:
    with closing(open_database(database_path)) as database:
        initialize_revisions(database)
        initialize_takes(database)
        initialize_frames(database)
        initialize_frozen_frames(database)
        initialize_receipts(database)
        initialize_snapshots(database)
        initialize_builtin_routes(database)
    return RehearsalServer(database_path, port)


def main() -> None:
    parser = argparse.ArgumentParser(description='Run the rehearsal HTTP workbench on loopback')
    parser.add_argument('--db', type=Path, required=True, help='workspace SQLite file')
    parser.add_argument('--port', type=int, default=8765)
    arguments = parser.parse_args()
    with create_server(arguments.db, arguments.port) as server:
        print(f'Rehearsal HTTP listening on 127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()
