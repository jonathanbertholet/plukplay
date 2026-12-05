#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
exec "$PWD/simulation/.venv/bin/mjpython" "$PWD/simulation/mecharm/harvest.py" --viewer "$@"
