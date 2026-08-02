#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
FREECAD_APP=${1:-/Applications/FreeCAD.app}
FREECAD_CMD="${FREECAD_APP}/Contents/Resources/bin/freecadcmd"

if [[ ! -x "${FREECAD_CMD}" ]]; then
  print -u2 "FreeCADCmd not found: ${FREECAD_CMD}"
  exit 2
fi

export PYTHONPATH="${REPO_DIR}/src"
export SEMACAD_TEST_DIAGNOSTICS=1
TEST_OUTPUT=$(mktemp -t semacad-freecad-test.XXXXXX)
trap 'rm -f "${TEST_OUTPUT}"' EXIT
"${FREECAD_CMD}" "${REPO_DIR}/tests/freecad/test_rectangle_pad.py" >"${TEST_OUTPUT}" 2>&1 || true
cat "${TEST_OUTPUT}"
if ! rg -q '^FREECAD_INTEGRATION_OK$' "${TEST_OUTPUT}"; then
  print -u2 "FreeCAD integration test did not reach its success sentinel"
  exit 1
fi
