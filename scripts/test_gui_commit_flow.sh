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

TEST_ROOT=$(mktemp -d -t semacad-gui-commit.XXXXXX)
OUTPUT="${TEST_ROOT}/gui-commit.log"
trap 'rm -rf "${TEST_ROOT}"' EXIT

unset QT_QPA_PLATFORM
export PYTHONNOUSERSITE=1
export PYTHONDONTWRITEBYTECODE=1
export SEMACAD_APP_RESOURCE="${APP}/Contents/Resources"
export SEMACAD_GUI_TEST_ROOT="${TEST_ROOT}/state"

"${EXECUTABLE}" \
  --safe-mode \
  --user-cfg "${TEST_ROOT}/user.cfg" \
  --system-cfg "${TEST_ROOT}/system.cfg" \
  "${REPO_DIR}/tests/freecad/test_gui_commit_flow.py" \
  >"${OUTPUT}" 2>&1 || true
cat "${OUTPUT}"
if ! rg -q '^SEMACAD_GUI_COMMIT_FLOW_OK$' "${OUTPUT}"; then
  print -u2 "semaCAD GUI preview/commit flow did not reach its success sentinel"
  exit 3
fi
