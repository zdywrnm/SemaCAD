#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
APP=${1:?signed semaCAD.app is required}
APP=${APP:A}
FREECAD_CMD="${APP}/Contents/Resources/bin/freecadcmd"
STATE=${SEMACAD_CONVERSATION_BENCHMARK_STATE:-${REPO_DIR}/artifacts/conversation-routing-30x3.json}
LOG=${SEMACAD_CONVERSATION_BENCHMARK_LOG:-${REPO_DIR}/artifacts/deepseek-conversation-routing.log}
RELEASE_COMMIT=${SEMACAD_RELEASE_COMMIT:-$(git -C "${REPO_DIR}" rev-parse HEAD)}
RELEASE_BUILD=${SEMACAD_RELEASE_BUILD:-$(/usr/libexec/PlistBuddy -c 'Print :CFBundleVersion' "${APP}/Contents/Info.plist")}

if [[ ! -x "${FREECAD_CMD}" ]]; then
  print -u2 "signed semaCAD FreeCADCmd is missing: ${FREECAD_CMD}"
  exit 2
fi

mkdir -p "${LOG:h}"
if [[ "${SEMACAD_CONVERSATION_BENCHMARK_RESET:-}" == "1" && -f "${STATE}" ]]; then
  RESET_BACKUP="${STATE:r}.pre-reset-$(date +%Y%m%d-%H%M%S).json"
  cp "${STATE}" "${RESET_BACKUP}"
  chmod 600 "${RESET_BACKUP}"
fi
export PYTHONNOUSERSITE=1
export PYTHONDONTWRITEBYTECODE=1
export SEMACAD_APP_RESOURCE="${APP}/Contents/Resources"
export SEMACAD_CONVERSATION_BENCHMARK_STATE="${STATE}"
export SEMACAD_BENCHMARK_RELEASE_COMMIT="${RELEASE_COMMIT}"
export SEMACAD_BENCHMARK_RELEASE_BUILD="${RELEASE_BUILD}"
export SEMACAD_CONVERSATION_BENCHMARK_RESET=${SEMACAD_CONVERSATION_BENCHMARK_RESET:-0}
set +e
"${FREECAD_CMD}" "${REPO_DIR}/tests/freecad/test_conversation_routing_benchmark.py" \
  >"${LOG}" 2>&1
FREECAD_STATUS=$?
set -e
chmod 600 "${LOG}"
rg 'SEMACAD_CONVERSATION_ROUTING_BENCHMARK_DONE|Traceback' "${LOG}" || true
if [[ ! -f "${STATE}" ]]; then
  print -u2 "conversation routing benchmark produced no state; freecadStatus=${FREECAD_STATUS}"
  rg 'SEMACAD_CONVERSATION_ROUTING_BENCHMARK_FATAL' "${LOG}" >&2 || true
  exit 4
fi
chmod 600 "${STATE}"
if ! rg -q '^SEMACAD_CONVERSATION_ROUTING_BENCHMARK_DONE passed=90/90 falsePromotions=0 ' "${LOG}"; then
  print -u2 "conversation routing benchmark failed; log=${LOG}"
  exit 3
fi
python3 "${REPO_DIR}/scripts/finalize_benchmark_evidence.py" \
  "${STATE}" "${LOG}" \
  --release-commit "${RELEASE_COMMIT}" \
  --release-build "${RELEASE_BUILD}"
