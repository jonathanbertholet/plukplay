"""Loopback operator console and its API."""

import re
from typing import Literal
from urllib.error import URLError

from fastapi import Depends, FastAPI, Header, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, FiniteFloat, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .operator import IK_URL, RECORDER_URL, ROOT, STATION_URL, Operator, unavailable


class Vector(BaseModel):
    x: FiniteFloat
    y: FiniteFloat
    z: FiniteFloat


class Rotation(BaseModel):
    roll: FiniteFloat
    pitch: FiniteFloat
    yaw: FiniteFloat


class PosePreview(BaseModel):
    arm_id: str = Field(min_length=1, max_length=128)
    position: Vector
    rpy: Rotation


class PickResult(BaseModel):
    apple_deposited: bool | None = None
    distractor_disturbed: bool | None = None
    cycle_seconds: FiniteFloat | None = Field(default=None, ge=0)
    failed_phase: Literal['perception', 'approach', 'seal', 'detach', 'carry', 'release'] | None = None


class AttemptEvent(BaseModel):
    kind: Literal['begin', 'mark', 'end']
    run_id: str | None = None
    label: str = Field(min_length=1, max_length=120)
    note: str = Field(default='', max_length=3000)
    outcome: Literal['success', 'partial', 'failed', 'blocked'] | None = None
    camera_id: str | None = Field(default=None, max_length=128)
    capture: bool = False
    record: bool = False
    result: PickResult | None = None

    @model_validator(mode='after')
    def valid_transition(self):
        if self.kind != 'begin' and self.run_id is None:
            raise ValueError('An attempt ID is required.')
        if (self.kind == 'end') != (self.outcome is not None):
            raise ValueError('Only a completed attempt requires an outcome.')
        if self.result is not None and self.kind != 'end':
            raise ValueError('Log pick results when closing the attempt.')
        return self


def local_request(origin: str | None = Header(default=None),
                  x_northstar: str | None = Header(default=None)):
    if (origin is not None and origin not in ('http://127.0.0.1:8780', 'http://localhost:8780')) or x_northstar != 'operator':
        raise HTTPException(403, 'Use the local Northstar console or its MCP tools.')


def create_app(mode):
    ops = Operator(mode)
    app = FastAPI(title='Northstar Operator', docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost'])

    @app.get('/api/config')
    def config():
        links = {'Rehearsal pilot': 'http://127.0.0.1:8765'} if mode == 'sim' else {} if mode == 'apple' else {
            'Station Viewer': STATION_URL, 'Recorder and replay': RECORDER_URL,
            'IK documentation': f'{IK_URL}/docs',
        }
        return {'mode': mode, 'links': links}

    @app.get('/api/observe')
    def observe():
        return ops.observe()

    @app.post('/api/preview', dependencies=[Depends(local_request)])
    def preview(pose: PosePreview):
        try:
            return {'executed': False, 'result': ops.preview_pose(
                pose.arm_id, pose.position.model_dump(), pose.rpy.model_dump())}
        except (URLError, OSError, ValueError) as error:
            return {'executed': False, 'error': unavailable(error)}

    @app.get('/api/frame', dependencies=[Depends(local_request)])
    def frame(camera_id: str | None = None):
        try:
            media, content = ops.image(camera_id)
            if media not in ('image/jpeg', 'image/png') or len(content) > 8 * 1024 * 1024:
                raise ValueError('Unsupported camera response.')
            return Response(content, media_type=media, headers={'Cache-Control': 'no-store'})
        except (URLError, OSError, ValueError, KeyError) as error:
            raise HTTPException(502, unavailable(error)) from error

    @app.get('/api/runs')
    def runs():
        return ops.list_runs()

    @app.get('/api/runs/{run_id}')
    def run(run_id: str):
        try:
            return ops.read_run(run_id)
        except (ValueError, FileNotFoundError) as error:
            raise HTTPException(404, str(error)) from error

    @app.post('/api/runs', dependencies=[Depends(local_request)])
    def event(data: AttemptEvent):
        try:
            return ops.log(**data.model_dump())
        except (ValueError, FileNotFoundError) as error:
            raise HTTPException(400, str(error)) from error

    @app.get('/api/runs/{run_id}/export')
    def export(run_id: str):
        try:
            return FileResponse(ops.log_path(run_id), media_type='application/x-ndjson',
                                filename=f'northstar-{run_id}.jsonl')
        except (ValueError, FileNotFoundError) as error:
            raise HTTPException(404, str(error)) from error

    @app.get('/api/runs/{run_id}/images/{filename}')
    def saved_frame(run_id: str, filename: str):
        if not re.fullmatch(r'[a-f0-9]{12}\.(jpg|png)', filename):
            raise HTTPException(404, 'Image not found.')
        try:
            path = ops.log_path(run_id).parent / filename
        except (ValueError, FileNotFoundError) as error:
            raise HTTPException(404, str(error)) from error
        if not path.is_file():
            raise HTTPException(404, 'Image not found.')
        return FileResponse(path)

    app.mount('/', StaticFiles(directory=ROOT / 'tools/foundation/web', html=True), name='console')
    return app
