#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
APP=${1:-${REPO_DIR}/dist/semaCAD.app}
EXECUTABLE="${APP}/Contents/Resources/bin/freecad"

if [[ ! -x "${EXECUTABLE}" ]]; then
  print -u2 "semaCAD GUI executable is missing: ${EXECUTABLE}"
  exit 2
fi

exec python3 "${REPO_DIR}/scripts/test_all_workbenches.py" \
  "${APP}" "${REPO_DIR}/tests/freecad/test_all_workbenches.py"
