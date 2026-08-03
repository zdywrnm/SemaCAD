#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
FREECAD_APP=${FREECAD_APP:-${REPO_DIR}/dist/semaCAD.app}
PYTHON="${FREECAD_APP}/Contents/Resources/bin/python"

if [[ ! -x "${PYTHON}" ]]; then
  print -u2 "FreeCAD bundled Python not found: ${PYTHON}"
  exit 2
fi

export FREECAD_RESOURCE="${FREECAD_APP}/Contents/Resources"
export QT_QPA_PLATFORM=offscreen
export PYTHONNOUSERSITE=1
export PYTHONDONTWRITEBYTECODE=1
exec "${PYTHON}" "${REPO_DIR}/tests/freecad/test_workbench_widgets.py"
