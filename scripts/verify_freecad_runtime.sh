#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
FREECAD_APP=${1:-/Applications/FreeCAD.app}
MODE=${2:-runtime}
FREECAD_CMD="${FREECAD_APP}/Contents/Resources/bin/freecadcmd"

if [[ ! -x "${FREECAD_CMD}" ]]; then
  print -u2 "FreeCADCmd not found: ${FREECAD_CMD}"
  exit 2
fi

if [[ "${MODE}" == "--require-pristine" ]]; then
  codesign --verify --deep --strict --verbose=2 "${FREECAD_APP}"
elif [[ "${MODE}" != "runtime" ]]; then
  print -u2 "Unknown verification mode: ${MODE}"
  exit 6
fi

ARCH=$(file "${FREECAD_APP}/Contents/MacOS/FreeCAD")
if [[ "${ARCH}" != *"arm64"* ]]; then
  print -u2 "FreeCAD runtime is not arm64"
  exit 3
fi

VERSION_OUTPUT=$("${FREECAD_CMD}" --version)
if [[ "${VERSION_OUTPUT}" != "FreeCAD 1.1.3"* ]]; then
  print -u2 "Expected FreeCAD 1.1.3, got: ${VERSION_OUTPUT}"
  exit 4
fi

export PYTHONPATH="${REPO_DIR}/src"
VERIFY_OUTPUT=$(mktemp -t semacad-runtime-verify.XXXXXX)
trap 'rm -f "${VERIFY_OUTPUT}"' EXIT
"${FREECAD_CMD}" "${REPO_DIR}/scripts/verify_runtime_in_freecad.py" >"${VERIFY_OUTPUT}" 2>&1 || true
cat "${VERIFY_OUTPUT}"
if ! rg -q '^SEMACAD_RUNTIME_OK ' "${VERIFY_OUTPUT}"; then
  print -u2 "FreeCAD runtime Python verification failed"
  exit 5
fi
