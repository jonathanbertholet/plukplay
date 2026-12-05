#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
if [[ -f config/install.local.env ]]; then source config/install.local.env; fi
exec "$PWD/simulation/.venv/bin/python" -m tools.foundation.launch "$@"
