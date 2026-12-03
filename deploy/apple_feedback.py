"""Serve existing Apple Picking feedback files on the Jetson's loopback interface."""

import argparse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, help='Directory with state.json and optional frame.jpg.')
    parser.add_argument('--port', type=int, default=8791)
    args = parser.parse_args()
    directory = args.directory.resolve()

    class Feedback(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send(self, code, body, media='application/json'):
            if not isinstance(body, bytes):
                body = json.dumps(body, allow_nan=False).encode()
            self.send_response(code)
            self.send_header('Content-Type', media)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            try:
                if self.path == '/state':
                    with (directory / 'state.json').open('rb') as stream:
                        payload = json.loads(stream.read(256 * 1024 + 1), parse_constant=reject_constant)
                        age = max(0, time.time() - file_timestamp(stream))
                    if not isinstance(payload, dict):
                        raise ValueError('state.json must contain one object.')
                    return self.send(200, {'source': 'apple-picking-feedback', 'file_age_seconds': round(age, 2),
                                           'served_at': datetime.now(timezone.utc).isoformat(), 'state': payload})
                if self.path == '/frame':
                    with (directory / 'frame.jpg').open('rb') as stream:
                        image = stream.read(8 * 1024 * 1024 + 1)
                    if not image.startswith(b'\xff\xd8') or len(image) > 8 * 1024 * 1024:
                        raise ValueError('frame.jpg must be a JPEG of 8 MiB or less.')
                    return self.send(200, image, 'image/jpeg')
                self.send(404, {'error': 'Unknown feedback path.'})
            except FileNotFoundError:
                self.send(404, {'error': 'Waiting for the event feedback producer.'})
            except (OSError, ValueError):
                self.send(422, {'error': 'The current feedback file is unreadable or has invalid data.'})

    with ThreadingHTTPServer(('127.0.0.1', args.port), Feedback) as server:
        print(f'Apple Picking feedback at http://127.0.0.1:{args.port}', flush=True)
        server.serve_forever()


def file_timestamp(stream):
    from os import fstat
    return fstat(stream.fileno()).st_mtime


def reject_constant(value):
    raise ValueError(f'JSON number must be finite: {value}')


if __name__ == '__main__':
    main()
