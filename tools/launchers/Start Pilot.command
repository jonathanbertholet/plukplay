#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
if [[ -f config/install.local.env ]]; then source config/install.local.env; fi
export EMBODIED_ROOT="${EMBODIED_ROOT:-$(cd .. && pwd)}"
pilot_python="$EMBODIED_ROOT/norma-core/software/station/examples/elrobot-ik-api/.venv/bin/python"
if [[ ! -x "$pilot_python" ]]; then
  printf '%s\n' 'The prepared ElRobot Python environment was not found. See tools/pilot/README.md.' >&2
  exit 1
fi
exec "$pilot_python" "$PWD/tools/pilot/launch.py"
