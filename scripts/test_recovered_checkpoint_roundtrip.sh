#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
APP=${1:-${REPO_DIR}/dist/semaCAD.app}
FIXTURE=${2:-${REPO_DIR}/tests/fixtures/recovered-flange-post.FCStd}
EXECUTABLE="${APP}/Contents/MacOS/FreeCAD"

if [[ ! -x "${EXECUTABLE}" ]]; then
    print -u2 "semaCAD GUI executable is missing: ${EXECUTABLE}"
    exit 2
fi
if [[ ! -f "${FIXTURE}" ]]; then
    print -u2 "recovered checkpoint fixture is missing: ${FIXTURE}"
    exit 2
fi

TEST_ROOT=$(mktemp -d -t semacad-recovered-roundtrip.XXXXXX)
OUTPUT="${TEST_ROOT}/roundtrip.log"
trap 'rm -rf "${TEST_ROOT}"' EXIT

unset QT_QPA_PLATFORM
export PYTHONNOUSERSITE=1
export PYTHONDONTWRITEBYTECODE=1
export SEMACAD_APP_RESOURCE="${APP}/Contents/Resources"
export SEMACAD_GUI_TEST_ROOT="${TEST_ROOT}/state"
export SEMACAD_RECOVERED_FIXTURE="${FIXTURE}"

"${EXECUTABLE}" \
    --safe-mode \
    --user-cfg "${TEST_ROOT}/user.cfg" \
    --system-cfg "${TEST_ROOT}/system.cfg" \
    "${REPO_DIR}/tests/freecad/test_recovered_checkpoint_roundtrip.py" \
    >"${OUTPUT}" 2>&1 || true
cat "${OUTPUT}"
if ! rg -q '^SEMACAD_RECOVERED_CHECKPOINT_ROUNDTRIP_OK$' "${OUTPUT}"; then
    print -u2 "recovered checkpoint fingerprint changed across saveCopy"
    exit 3
fi
