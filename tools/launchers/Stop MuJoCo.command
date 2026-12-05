#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
exec simulation/.venv/bin/python - <<'PY'
from pathlib import Path
import os, signal, subprocess
root=Path.cwd()
pid_file=root/'data/mujoco/viewer.pid'
if not pid_file.exists() or not pid_file.read_text().strip().isdigit():
    print('The simulator is already stopped.');raise SystemExit(0)
pid=int(pid_file.read_text().strip())
command=subprocess.run(['/bin/ps','-p',str(pid),'-o','command='],capture_output=True,text=True).stdout
if str(root/'simulation/run.py') not in command:
    print('No matching simulator process; nothing was stopped.');raise SystemExit(0)
os.kill(pid,signal.SIGINT)
print('Stopping the MuJoCo viewer. The scene and source files are kept.')
PY
