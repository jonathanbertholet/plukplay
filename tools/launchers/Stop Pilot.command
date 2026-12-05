#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
export EMBODIED_ROOT="${EMBODIED_ROOT:-$(cd .. && pwd)}"
exec "$EMBODIED_ROOT/norma-core/software/station/examples/elrobot-ik-api/.venv/bin/python" - <<'PY'
from pathlib import Path
import os, signal, subprocess
root = Path.cwd()
pid_file = root / 'data/pilot/pilot.pid'
if not pid_file.exists() or not pid_file.read_text().strip().isdigit():
    print('The pilot is already stopped.')
    raise SystemExit(0)
pid = int(pid_file.read_text().strip())
try:
    command = subprocess.check_output(['/bin/ps', '-p', str(pid), '-o', 'command='], text=True).strip()
except subprocess.CalledProcessError:
    print('The pilot is already stopped.')
    raise SystemExit(0)
if str(root / 'tools/pilot/launch.py') not in command:
    raise SystemExit('That process is not this pilot; nothing was stopped.')
os.kill(pid, signal.SIGINT)
print('Stopping the pilot, Station and IK services. Saved notes are kept.')
PY
