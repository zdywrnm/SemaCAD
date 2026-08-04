#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
APP=${1:-${REPO_DIR}/dist/semaCAD.app}
APP=${APP:A}
FREECAD_CMD="${APP}/Contents/Resources/bin/freecadcmd"

if [[ ! -x "${FREECAD_CMD}" ]]; then
  print -u2 "signed semaCAD FreeCADCmd is missing: ${FREECAD_CMD}"
  exit 2
fi

TEST_ROOT=$(mktemp -d -t semacad-deepseek-live.XXXXXX)
OUTPUT="${TEST_ROOT}/deepseek-live.log"
trap 'rm -rf "${TEST_ROOT}"' EXIT

export PYTHONNOUSERSITE=1
export PYTHONDONTWRITEBYTECODE=1
export SEMACAD_APP_RESOURCE="${APP}/Contents/Resources"
"${FREECAD_CMD}" "${REPO_DIR}/tests/freecad/test_deepseek_live.py" >"${OUTPUT}" 2>&1 || true
cat "${OUTPUT}"
if ! rg -q '^SEMACAD_DEEPSEEK_LIVE_OK ' "${OUTPUT}"; then
  print -u2 "DeepSeek live Agent Runtime test did not reach its success sentinel"
  exit 3
fi
