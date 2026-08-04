#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
APP=${1:?signed semaCAD.app is required}
FREECAD_CMD="${APP}/Contents/Resources/bin/freecadcmd"
STATE=${SEMACAD_CONVERSATION_BENCHMARK_STATE:-${REPO_DIR}/artifacts/deepseek-conversation-routing-state.json}
LOG=${SEMACAD_CONVERSATION_BENCHMARK_LOG:-${REPO_DIR}/artifacts/deepseek-conversation-routing.log}

if [[ ! -x "${FREECAD_CMD}" ]]; then
  print -u2 "signed semaCAD FreeCADCmd is missing: ${FREECAD_CMD}"
  exit 2
fi

mkdir -p "${LOG:h}"
export PYTHONNOUSERSITE=1
export PYTHONDONTWRITEBYTECODE=1
export SEMACAD_APP_RESOURCE="${APP}/Contents/Resources"
export SEMACAD_CONVERSATION_BENCHMARK_STATE="${STATE}"
"${FREECAD_CMD}" "${REPO_DIR}/tests/freecad/test_conversation_routing_benchmark.py" \
  >"${LOG}" 2>&1
chmod 600 "${LOG}" "${STATE}"
rg 'SEMACAD_CONVERSATION_ROUTING_BENCHMARK_DONE|Traceback' "${LOG}" || true
if ! rg -q '^SEMACAD_CONVERSATION_ROUTING_BENCHMARK_DONE passed=90/90 falsePromotions=0 ' "${LOG}"; then
  print -u2 "conversation routing benchmark failed; log=${LOG}"
  exit 3
fi
