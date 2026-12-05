#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
if [[ -f config/install.local.env ]]; then source config/install.local.env; fi
export EMBODIED_ROOT="${EMBODIED_ROOT:-$(cd .. && pwd)}"
exec "$PWD/simulation/.venv/bin/mjpython" "$PWD/simulation/run.py"
