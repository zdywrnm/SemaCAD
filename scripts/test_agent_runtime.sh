#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
FREECAD_APP=${FREECAD_APP:-${REPO_DIR}/dist/semaCAD.app}

export PYTHONNOUSERSITE=1
export PYTHONDONTWRITEBYTECODE=1

"${REPO_DIR}/scripts/verify_freecad_runtime.sh" "${FREECAD_APP}" >/dev/null
exec "${FREECAD_APP}/Contents/Resources/bin/python" \
  "${REPO_DIR}/scripts/smoke_agent_runtime.py"
