"""Task planning, offline ElRobot IK, and local run notes. No motion endpoints."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import threading
from urllib.error import URLError
from urllib.request import urlopen
import uuid
import xml.etree.ElementTree as ET

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

ROOT = Path(__file__).resolve().parents[1]
PROJECT_FILE = ROOT / 'config/pilot.local.json'
RUNS_FILE = ROOT / 'runs/results.jsonl'
LOCK = threading.Lock()
MODEL = None
IK = None
LINKS = None

class Point(BaseModel):
    x: float = Field(ge=0.07, le=0.25)
    y: float = Field(ge=-0.16, le=0.16)

class Project(BaseModel):
    task: str = Field(default='Place one object in a marked target zone', min_length=1, max_length=300)
    pick: Point = Field(default_factory=lambda: Point(x=0.16, y=0.04))
    place: Point = Field(default_factory=lambda: Point(x=0.16, y=-0.04))
    grip_height: float = Field(default=0.055, ge=0.035, le=0.12)
    clearance: float = Field(default=0.035, ge=0.015, le=0.08)
    yaw_deg: float = Field(default=0, ge=-90, le=90)

class RunNote(BaseModel):
    kind: str = Field(pattern=r'^(rehearsal|manual_hardware_trial)$')
    result: str = Field(pattern=r'^(previewed|success|partial|failed|not_run)$')
    notes: str = Field(default='', max_length=3000)
    project: Project

app = FastAPI(title='North Star Pilot', docs_url=None, redoc_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost'])

def load_project():
    if PROJECT_FILE.exists():
        return Project.model_validate_json(PROJECT_FILE.read_text())
    return Project()

def save_project(project):
    PROJECT_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp = PROJECT_FILE.with_suffix('.tmp')
    temp.write_text(project.model_dump_json(indent=2) + '\n')
    temp.replace(PROJECT_FILE)

def model():
    global MODEL, IK, LINKS
    if MODEL is None:
        from elrobot_ik import URDF_PATH
        from elrobot_ik.kinematics.model import ElrobotModel, MOTOR_JOINTS
        from elrobot_ik.kinematics.ik import IKSolver
        candidate = ElrobotModel()
        tree = ET.parse(URDF_PATH)
        children = {j.attrib['name']: j.find('child').attrib['link'] for j in tree.getroot().findall('joint')}
        LINKS = [children[name] for name in MOTOR_JOINTS[:7]]
        MODEL, IK = candidate, IKSolver(candidate)
    return MODEL, IK

def solve_plan(project):
    from elrobot_ik.kinematics.model import TCP_FRAME
    from elrobot_ik.kinematics.transforms import make_transform, rpy_to_rotation, urdf_to_world
    z = project.grip_height
    high = z + project.clearance
    p, q = project.pick, project.place
    steps = [
        ('Approach object', p.x, p.y, high, 'open'),
        ('Lower to object', p.x, p.y, z, 'open'),
        ('Grasp object', p.x, p.y, z, 'close'),
        ('Lift object', p.x, p.y, high, 'hold'),
        ('Travel above target', q.x, q.y, high, 'hold'),
        ('Lower into target', q.x, q.y, z, 'hold'),
        ('Release object', q.x, q.y, z, 'open'),
        ('Retreat', q.x, q.y, high, 'open'),
    ]
    output = []
    with LOCK:
        robot, solver = model()
        seed = [0.0] * 8
        rotation = rpy_to_rotation(-math.pi / 2, 0, math.radians(project.yaw_deg))
        for label, x, y, height, gripper in steps:
            target = make_transform(rotation, [x, y, height])
            result = solver.solve_pose(target, seed, accept=lambda a: not robot.collisions(a).any)
            robot.set_angles(result.angles)
            collisions = robot.collisions(result.angles)
            points = [[0.0, 0.0, 0.0]]
            points += [urdf_to_world(robot.frame_urdf(link))[:3, 3].tolist() for link in LINKS]
            points.append(urdf_to_world(robot.frame_urdf(TCP_FRAME))[:3, 3].tolist())
            output.append({
                'label': label, 'position': [x, y, height], 'gripper': gripper,
                'reachable': bool(result.reachable),
                'collision_free': not collisions.any,
                'position_error_mm': round(result.position_error * 1000, 2),
                'angle_error_deg': round(math.degrees(result.angle_error), 2),
                'joint_angles_deg': [round(math.degrees(a), 2) for a in result.angles],
                'arm_points': points,
                'collisions': {'self': collisions.self_pairs, 'table': collisions.table_pairs},
            })
            if result.reachable and not collisions.any:
                seed = list(result.angles)
    return {'mode': 'offline_model_preview', 'hardware_enabled': False,
            'all_waypoints_valid': all(s['reachable'] and s['collision_free'] for s in output),
            'steps': output,
            'scope': 'URDF waypoint checks; no calibrated servo mapping, swept-path or object-collision validation.'}

@app.get('/api/project')
def project_get():
    return load_project()

@app.put('/api/project')
def project_put(project: Project):
    with LOCK:
        save_project(project)
    return project

@app.post('/api/plan')
async def plan(project: Project):
    try:
        return await asyncio.to_thread(solve_plan, project)
    except Exception as e:
        raise HTTPException(500, f'Model preview could not finish: {e}') from e

def read_health():
    try:
        with urlopen('http://127.0.0.1:18020/api/v1/health', timeout=2) as r:
            health = json.load(r)
        return {'station': bool(health.get('station_connected')), 'ik': True,
                'hardware_enabled': False, 'mode': 'Rehearsal', 'health': health}
    except (URLError, OSError, ValueError):
        return {'station': False, 'ik': False, 'hardware_enabled': False, 'mode': 'Rehearsal'}

@app.get('/api/status')
async def status():
    return await asyncio.to_thread(read_health)

@app.get('/api/runs')
def runs():
    with LOCK:
        if not RUNS_FILE.exists():
            return []
        return [json.loads(line) for line in RUNS_FILE.read_text().splitlines() if line.strip()][-100:][::-1]

@app.post('/api/runs')
def add_run(note: RunNote):
    record = {'run_id': str(uuid.uuid4())[:8], 'timestamp': datetime.now(timezone.utc).isoformat(), **note.model_dump()}
    with LOCK:
        RUNS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with RUNS_FILE.open('a') as f:
            f.write(json.dumps(record) + '\n')
    return record

@app.get('/api/runs/export')
def export_runs():
    if not RUNS_FILE.exists():
        raise HTTPException(404, 'Save a trial first.')
    return FileResponse(RUNS_FILE, media_type='application/x-ndjson', filename='north-star-runs.jsonl')

app.mount('/', StaticFiles(directory=Path(__file__).parent / 'web', html=True), name='dashboard')
