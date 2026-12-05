"""Start the local console and the resources selected for this operator session."""

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
from contextlib import ExitStack

import uvicorn

from .operator import ROOT, OPERATOR_URL
from .webapp import create_app

VENDOR = ROOT / 'vendor/generaloid'
BASE = Path(os.environ.get('EMBODIED_ROOT', ROOT.parent)).resolve()


def listening(port):
    with socket.socket() as sock:
        sock.settimeout(0.25)
        return sock.connect_ex(('127.0.0.1', port)) == 0


def stop(process):
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def start(stack, name, args, folder, *, cwd=ROOT, env=None):
    log = stack.enter_context((folder / f'{name}.log').open('a'))
    process = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                               stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    stack.callback(stop, process)
    return process


def jetson_settings(host):
    path = ROOT / 'config/event.local.json'
    config = json.loads(path.read_text()) if path.exists() else {}
    host = host or config.get('ssh_host')
    if not isinstance(host, str) or not host or host.startswith('-') or any(c.isspace() for c in host):
        raise SystemExit('Pass --jetson USER@JETSON_HOST or set ssh_host in config/event.local.json.')
    ports = [config.get('station_tcp_port', 8888), config.get('station_web_port', 8889)]
    if any(type(p) is not int or not 1 <= p <= 65535 for p in ports):
        raise SystemExit('Station ports must be integers between 1 and 65535.')
    return host, ports, config


def tunnel(stack, folder, host, forwards):
    args = ['ssh', '-N', '-T', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes',
            '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=2']
    for local, remote in forwards:
        if listening(local):
            raise SystemExit(f'Local port {local} is already in use.')
        args.extend(('-L', f'127.0.0.1:{local}:127.0.0.1:{remote}'))
    start(stack, 'ssh', [*args, '--', host], folder)


def start_jetson(stack, folder, host):
    host, ports, config = jetson_settings(host)
    for port in (19820, 18900):
        if listening(port):
            raise SystemExit(f'Local port {port} is already in use.')
    ik = BASE / 'norma-core/software/station/examples/elrobot-ik-api/.venv/bin/elrobot-ik'
    python = VENDOR / '.venv/bin/python'
    if not ik.is_file() or not python.is_file():
        raise SystemExit('The prepared ElRobot IK and Generaloid environments are required.')
    tunnel(stack, folder, host, ((19888, ports[0]), (19889, ports[1])))
    start(stack, 'ik', [str(ik)], folder, env={**os.environ, 'IK_HOST': '127.0.0.1', 'IK_PORT': '19820',
                                              'STATION_URL': 'ws://127.0.0.1:19889/api',
                                              'MOTION_SPEED': '200', 'MOTION_ACCEL': '10'})
    recorder_env = {**os.environ, 'NORMA_CORE_REPO': str(BASE / 'norma-core'),
                    'RECORDER_DIR': str(folder / 'recordings')}
    for key, name in (('leader_bus_id', 'ROBOT_LEADER_SERIAL'), ('follower_bus_id', 'ROBOT_BUS_SERIAL')):
        if config.get(key):
            recorder_env[name] = str(config[key])
    camera_roles = config.get('recorder_camera_roles')
    recorder_env['RECORDER_CAM_ROLES'] = camera_roles if isinstance(camera_roles, str) else ''
    start(stack, 'recorder', [str(python), '-m', 'tools.foundation.recorder'], folder, env=recorder_env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    backends = parser.add_mutually_exclusive_group()
    backends.add_argument('--jetson', nargs='?', const='', metavar='USER@HOST', help='Read Apple Picking feedback from a configured Jetson.')
    backends.add_argument('--event-notes', action='store_true', help='Log Apple Picking trials without a board connection.')
    backends.add_argument('--elrobot-station', nargs='?', const='', metavar='USER@HOST',
                          help='Use the earlier ElRobot/NormaCore Station setup.')
    args = parser.parse_args()
    if listening(8780):
        raise SystemExit(f'Northstar operator is already running at {OPERATOR_URL}. Stop it to change backend.')
    mode = 'jetson' if args.elrobot_station is not None else 'apple' if args.jetson is not None or args.event_notes else 'sim'
    folder = ROOT / 'data/foundation' / mode
    folder.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        if mode == 'jetson':
            start_jetson(stack, folder, args.elrobot_station)
        elif args.jetson is not None:
            host, _, config = jetson_settings(args.jetson)
            remote_port = config.get('apple_feedback_port', 8791)
            if type(remote_port) is not int or not 1 <= remote_port <= 65535:
                raise SystemExit('apple_feedback_port must be an integer between 1 and 65535.')
            tunnel(stack, folder, host, ((19891, remote_port),))
        elif mode == 'sim' and not listening(18890):
            start(stack, 'mujoco', [str(ROOT / 'tools/launchers/Start MuJoCo.command')], folder)
        print(f'Northstar operator ({mode}) at {OPERATOR_URL}\nPress Ctrl+C to stop this session.', flush=True)
        uvicorn.run(create_app(mode), host='127.0.0.1', port=8780, log_level='info', access_log=False)


if __name__ == '__main__':
    main()
