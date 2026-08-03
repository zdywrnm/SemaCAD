#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
FREECAD_APP=${1:-${REPO_DIR}/dist/semaCAD.app}
FREECAD_CMD="${FREECAD_APP}/Contents/Resources/bin/freecadcmd"

if [[ ! -x "${FREECAD_CMD}" ]]; then
  print -u2 "FreeCADCmd not found: ${FREECAD_CMD}"
  exit 2
fi

export PYTHONPATH="${REPO_DIR}/src"
export PYTHONNOUSERSITE=1
export PYTHONDONTWRITEBYTECODE=1
export SEMACAD_TEST_DIAGNOSTICS=1
TEST_ROOT=$(mktemp -d -t semacad-freecad-test.XXXXXX)
trap 'rm -rf "${TEST_ROOT}"' EXIT

RECTANGLE_OUTPUT="${TEST_ROOT}/rectangle.log"
"${FREECAD_CMD}" "${REPO_DIR}/tests/freecad/test_rectangle_pad.py" >"${RECTANGLE_OUTPUT}" 2>&1 || true
cat "${RECTANGLE_OUTPUT}"
if ! rg -q '^FREECAD_INTEGRATION_OK$' "${RECTANGLE_OUTPUT}"; then
  print -u2 "FreeCAD rectangle integration test did not reach its success sentinel"
  exit 1
fi

RESTORE_OUTPUT="${TEST_ROOT}/checkpoint-restore.log"
"${FREECAD_CMD}" "${REPO_DIR}/tests/freecad/test_checkpoint_restore.py" >"${RESTORE_OUTPUT}" 2>&1 || true
cat "${RESTORE_OUTPUT}"
if ! rg -q '^SEMACAD_CHECKPOINT_RESTORE_OK$' "${RESTORE_OUTPUT}"; then
  print -u2 "FreeCAD checkpoint restore test did not reach its success sentinel"
  exit 1
fi

EDIT_OUTPUT="${TEST_ROOT}/edit-sketch.log"
"${FREECAD_CMD}" "${REPO_DIR}/tests/freecad/test_edit_sketch.py" >"${EDIT_OUTPUT}" 2>&1 || true
cat "${EDIT_OUTPUT}"
if ! rg -q '^SEMACAD_EDIT_SKETCH_OK$' "${EDIT_OUTPUT}"; then
  print -u2 "FreeCAD edit-sketch integration test did not reach its success sentinel"
  exit 1
fi

L2_OUTPUT="${TEST_ROOT}/l2-capabilities.log"
"${FREECAD_CMD}" "${REPO_DIR}/tests/freecad/test_l2_capabilities.py" >"${L2_OUTPUT}" 2>&1 || true
cat "${L2_OUTPUT}"
if ! rg -q '^SEMACAD_L2_CAPABILITIES_OK$' "${L2_OUTPUT}"; then
  print -u2 "FreeCAD L2 capabilities test did not reach its success sentinel"
  exit 1
fi
