#!/usr/bin/env bash
# Linux / macOS (for example a cloud session): create the simulator's Python
# virtual environment and install its dependencies. Windows: setup_env.ps1.
#   bash sim/setup_env.sh              -> .venv inside sim/
#   bash sim/setup_env.sh /tmp/golfsim -> venv elsewhere
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
VENV="${1:-$HERE/.venv}"

python3 -m venv "$VENV"
"$VENV/bin/python" -m pip install -q -r "$HERE/requirements.txt" kiutils
"$VENV/bin/python" -c "import numpy, scipy, matplotlib, pytest, manifold3d, trimesh; print('environment OK')"
echo "Activate with:  source $VENV/bin/activate"
