#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
FREECAD_APP=${1:-/Applications/FreeCAD.app}
MODE=${2:-runtime}
FREECAD_CMD="${FREECAD_APP}/Contents/Resources/bin/freecadcmd"

export PYTHONNOUSERSITE=1
export PYTHONDONTWRITEBYTECODE=1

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
if [[ "${MODE}" == "--require-pristine" ]]; then
  if [[ "${VERSION_OUTPUT}" != "FreeCAD 1.1.3"* ]]; then
    print -u2 "Expected pristine FreeCAD 1.1.3, got: ${VERSION_OUTPUT}"
    exit 4
  fi
  # Running a Python file makes FreeCAD's embedded interpreter populate caches
  # inside its application bundle before the file's first line executes.  A
  # pristine build source must therefore be limited to non-Python probes.
  codesign --verify --deep --strict --verbose=2 "${FREECAD_APP}"
  print "SEMACAD_SOURCE_PRISTINE_OK architecture=arm64 version=FreeCAD-1.1.3"
  exit 0
fi

if [[ "${VERSION_OUTPUT}" != "FreeCAD 1.1.3"* && \
      "${VERSION_OUTPUT}" != "semaCAD 0.1.0"* && \
      "${VERSION_OUTPUT}" != "semaCAD 0.2.0"* ]]; then
  print -u2 "Expected FreeCAD 1.1.3 or a supported branded semaCAD runtime, got: ${VERSION_OUTPUT}"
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
