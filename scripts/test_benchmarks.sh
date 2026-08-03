#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
FREECAD_APP=${FREECAD_APP:-/Applications/FreeCAD.app}
FREECAD_CMD="${FREECAD_APP}/Contents/Resources/bin/freecadcmd"

if [[ ! -x "${FREECAD_CMD}" ]]; then
  print -u2 "FreeCAD benchmark runtime not found: ${FREECAD_APP}"
  exit 2
fi

OUTPUT=$(mktemp -t semacad-benchmark.XXXXXX)
trap 'rm -f "${OUTPUT}"' EXIT
"${FREECAD_CMD}" "${REPO_DIR}/tests/freecad/test_benchmark_positive.py" >"${OUTPUT}" 2>&1 || true
cat "${OUTPUT}"
if ! rg -q '^SEMACAD_BENCHMARK_POSITIVE_OK$' "${OUTPUT}"; then
  print -u2 "semaCAD deterministic positive smoke benchmark failed"
  exit 3
fi
