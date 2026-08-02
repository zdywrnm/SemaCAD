#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
FREECAD_APP=${FREECAD_APP:-/Applications/FreeCAD.app}

"${REPO_DIR}/scripts/verify_freecad_runtime.sh" "${FREECAD_APP}" >/dev/null
exec "${FREECAD_APP}/Contents/Resources/bin/python" \
  "${REPO_DIR}/scripts/smoke_agent_runtime.py"
