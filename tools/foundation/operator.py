"""Observe an active Northstar session and record evidence without sending motion."""

import base64
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
OPERATOR_URL = 'http://127.0.0.1:8780'
IK_URL = 'http://127.0.0.1:19820'
RECORDER_URL = 'http://127.0.0.1:18900'
SIM_URL = 'http://127.0.0.1:18890'
STATION_URL = 'http://127.0.0.1:19889'
APPLE_FEEDBACK_URL = 'http://127.0.0.1:19891'
HTTP = build_opener(ProxyHandler({}))
ID_PATTERN = re.compile(r'[a-f0-9]{12}')


def request(url, body=None, *, timeout=4, headers=None, raw=False):
    kwargs = dict(headers=headers or {})
    if body is not None:
        kwargs['data'] = json.dumps(body, allow_nan=False).encode()
        kwargs['headers'] = {**kwargs['headers'], 'Content-Type': 'application/json'}
    with HTTP.open(Request(url, **kwargs), timeout=timeout) as response:
        if raw:
            return response.headers.get_content_type(), response.read(8 * 1024 * 1024 + 1)
        return json.load(response)


def unavailable(error):
    if isinstance(error, HTTPError):
        try:
            detail = json.load(error)
        except (ValueError, OSError):
            detail = {'detail': error.reason}
        return {'available': False, 'http_status': error.code, 'response': detail}
    return {'available': False, 'detail': str(error)}


def probe(url, *, headers=None, timeout=1):
    try:
        return {'available': True, 'data': request(url, headers=headers, timeout=timeout)}
    except (URLError, OSError, ValueError) as error:
        return unavailable(error)


class Operator:
    def __init__(self, mode):
        self.mode = mode
        self.directory = ROOT / 'data/foundation' / mode
        self.directory.mkdir(parents=True, exist_ok=True)
        self.lock = Lock()

    def simulator_headers(self):
        token = (ROOT / 'data/mujoco/control.token').read_text().strip()
        return {'Authorization': f'Bearer {token}'}

    def observe(self):
        timestamp = datetime.now(timezone.utc).isoformat()
        if self.mode == 'sim':
            try:
                sim = probe(f'{SIM_URL}/state', headers=self.simulator_headers())
            except OSError:
                sim = {'available': False, 'detail': 'Open Start MuJoCo.command.'}
            return {'mode': self.mode, 'timestamp': timestamp, 'simulator': sim}
        if self.mode == 'apple':
            return {'mode': self.mode, 'timestamp': timestamp,
                    'feedback': probe(f'{APPLE_FEEDBACK_URL}/state')}
        return {
            'mode': self.mode, 'timestamp': timestamp,
            'health': probe(f'{IK_URL}/api/v1/health'),
            'arms': probe(f'{IK_URL}/api/v1/arms'),
            'cameras': probe(f'{IK_URL}/api/v1/cameras'),
            'recorder': probe(f'{RECORDER_URL}/health'),
        }

    def image(self, camera_id=None):
        if self.mode == 'sim':
            result = request(f'{SIM_URL}/command', {'action': 'render'},
                             headers=self.simulator_headers(), timeout=20)
            return 'image/png', base64.b64decode(result['png_base64'], validate=True)
        if self.mode == 'apple':
            return request(f'{APPLE_FEEDBACK_URL}/frame', raw=True)
        if camera_id is None:
            cameras = request(f'{IK_URL}/api/v1/cameras')
            if not cameras:
                raise ValueError('Station has no camera frames yet.')
            camera_id = cameras[0]['id']
        return request(f'{IK_URL}/api/v1/cameras/{quote(camera_id, safe="")}/image', raw=True)

    def preview_pose(self, arm_id, position, rpy):
        if self.mode != 'jetson':
            raise ValueError('Use the rehearsal pilot for offline IK. Pose preview here requires Jetson mode.')
        arms = request(f'{IK_URL}/api/v1/arms')
        if not any(arm['id'] == arm_id and arm['role'] == 'follower' for arm in arms):
            raise ValueError('Choose a follower ID returned by observe.')
        payload = {'position': position, 'orientation': {'rpy': rpy}, 'execute': False}
        return request(f'{IK_URL}/api/v1/arms/{quote(arm_id, safe="")}/move-to', payload, timeout=20)

    def _run_directory(self, run_id):
        if not ID_PATTERN.fullmatch(run_id):
            raise ValueError('Invalid attempt ID.')
        return self.directory / run_id

    def log_path(self, run_id):
        path = self._run_directory(run_id) / 'timeline.jsonl'
        if not path.is_file():
            raise FileNotFoundError('Attempt not found.')
        return path

    def read_run(self, run_id):
        with self.lock:
            return [json.loads(line) for line in self.log_path(run_id).read_text().splitlines()]

    def list_runs(self):
        summaries = []
        with self.lock:
            paths = [path for path in self.directory.glob('*/timeline.jsonl')
                     if ID_PATTERN.fullmatch(path.parent.name)]
            for path in sorted(paths, key=lambda p: p.stat().st_mtime, reverse=True)[:50]:
                with path.open() as stream:
                    first = json.loads(next(stream))
                    last = first
                    for line in stream:
                        last = json.loads(line)
                summaries.append({'id': path.parent.name, 'label': first['label'],
                                  'updated': last['timestamp'], 'latest': last['kind'],
                                  'outcome': last.get('outcome')})
        return summaries

    def log(self, kind, label, note, *, run_id=None, outcome=None, camera_id=None,
            capture=False, record=False, result=None):
        if kind == 'begin':
            run_id = uuid4().hex[:12]
        directory = self._run_directory(run_id)
        event = {'id': uuid4().hex[:12], 'run_id': run_id, 'kind': kind,
                 'label': label, 'note': note, 'outcome': outcome, 'result': result, 'state': self.observe()}
        event['timestamp'] = event['state']['timestamp']
        image = None
        if capture:
            try:
                content_type, image = self.image(camera_id)
                suffix = {'image/jpeg': 'jpg', 'image/png': 'png'}.get(content_type)
                if suffix is None or len(image) > 8 * 1024 * 1024:
                    raise ValueError('Unsupported image type or size.')
                event['image'] = f"{event['id']}.{suffix}"
                event['image_received_at'] = datetime.now(timezone.utc).isoformat()
            except (URLError, OSError, ValueError, KeyError) as error:
                event['capture_error'] = unavailable(error)
        with self.lock:
            if kind == 'begin':
                directory.mkdir(exist_ok=False)
                path = directory / 'timeline.jsonl'
            else:
                path = self.log_path(run_id)
                lines = path.read_text().splitlines()
                last = json.loads(lines[-1])
                if last['kind'] == 'end':
                    raise ValueError('This attempt is closed. Start a new attempt to retry.')
                event['recording_id'] = json.loads(lines[0]).get('recording_id')
            if 'image' in event:
                (directory / event['image']).write_bytes(image)
            if self.mode == 'jetson':
                try:
                    self._record_event(event, record)
                except (URLError, OSError, ValueError, KeyError) as error:
                    event['recorder_error'] = unavailable(error)
            with path.open('a') as stream:
                stream.write(json.dumps(event, allow_nan=False) + '\n')
        return event

    @staticmethod
    def _record_event(event, record):
        if event['kind'] == 'begin' and record:
            health = event['state']['recorder'].get('data', {})
            if not health.get('station_reachable'):
                raise ValueError('The recorder has no Station connection.')
            session = request(f'{RECORDER_URL}/recordings', {
                'name': f"northstar-{event['run_id']}", 'note': event['label'],
            })
            event['recording_id'] = session['id']
        recording_id = event.get('recording_id')
        if not recording_id:
            return
        path = f'{RECORDER_URL}/recordings/{quote(recording_id, safe="")}'
        try:
            request(f'{path}/markers', {'label': event['label'], 'data': {
                'run_id': event['run_id'], 'phase': event['kind'], 'outcome': event['outcome'],
            }})
        finally:
            if event['kind'] == 'end':
                request(f'{path}/stop', {})
