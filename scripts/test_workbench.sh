#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
SEMACAD_APP=${1:-${REPO_DIR}/dist/semaCAD.app}
FREECAD_RUNTIME=${FREECAD_RUNTIME:-${SEMACAD_APP}}
FREECAD_CMD="${FREECAD_RUNTIME}/Contents/Resources/bin/freecadcmd"

export PYTHONNOUSERSITE=1
export PYTHONDONTWRITEBYTECODE=1

if [[ ! -d "${SEMACAD_APP}/Contents/Resources/Mod/SemaCAD" ]]; then
  print -u2 "semaCAD development app not found: ${SEMACAD_APP}"
  exit 2
fi
if [[ ! -x "${FREECAD_CMD}" ]]; then
  print -u2 "FreeCAD test runtime not found: ${FREECAD_RUNTIME}"
  exit 2
fi

OUTPUT=$(mktemp -t semacad-workbench-test.XXXXXX)
trap 'rm -f "${OUTPUT}"' EXIT
"${FREECAD_CMD}" "${REPO_DIR}/tests/freecad/test_workbench_registration.py" >"${OUTPUT}" 2>&1 || true
cat "${OUTPUT}"
if ! rg -q '^SEMACAD_WORKBENCH_REGISTRATION_OK$' "${OUTPUT}"; then
  print -u2 "semaCAD Workbench registration test failed"
  exit 3
fi
