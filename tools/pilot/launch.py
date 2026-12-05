"""Launch the local pilot and hardware-disabled Station/IK services."""
from pathlib import Path
import os
import socket
import subprocess
import sys

import uvicorn

ROOT = Path(__file__).resolve().parents[2]
BASE = Path(os.environ.get('EMBODIED_ROOT', str(ROOT.parent))).resolve()
DATA = ROOT / 'data/pilot'
DATA.mkdir(parents=True, exist_ok=True)
children = []
logs = []

def available(port):
    with socket.socket() as s:
        try:
            s.bind(('127.0.0.1', port))
        except OSError:
            raise SystemExit(f'Port {port} is already in use. Close the earlier pilot before starting another.')

def child(args, name, env=None):
    log = (DATA / f'{name}.log').open('a')
    logs.append(log)
    p = subprocess.Popen(args, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    children.append(p)

if __name__ == '__main__':
    for port in (8765, 18889, 18888, 18020):
        available(port)
    (DATA / 'pilot.pid').write_text(str(os.getpid()) + '\n')
    try:
        child([str(BASE / 'station/station'), '--config', str(Path(__file__).with_name('station.yaml')),
               '--web', '127.0.0.1:18889', '--tcp', '127.0.0.1:18888',
               '--normfs-base-folder', str(DATA / 'station'), '--normfs-persistence-mode', 'memory-only'], 'station')
        env = os.environ.copy()
        env.update(STATION_URL='ws://127.0.0.1:18889/api', IK_HOST='127.0.0.1',
                   IK_PORT='18020', MOTION_SPEED='200', MOTION_ACCEL='10')
        child([str(BASE / 'norma-core/software/station/examples/elrobot-ik-api/.venv/bin/elrobot-ik')], 'ik', env)
        sys.path.insert(0, str(ROOT))
        from tools.pilot.app import app
        print('\nNorth Star pilot: http://127.0.0.1:8765\nHardware drivers are disabled. Press Ctrl+C here to stop all three services.\n', flush=True)
        uvicorn.run(app, host='127.0.0.1', port=8765, log_level='info')
    finally:
        for p in reversed(children):
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
        for log in logs:
            log.close()
        (DATA / 'pilot.pid').write_text('stopped\n')
