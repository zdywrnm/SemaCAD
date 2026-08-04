#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
APP=${1:-${REPO_DIR}/dist/semaCAD.app}
APP=${APP:A}
FREECAD_CMD="${APP}/Contents/Resources/bin/freecadcmd"
STATE=${SEMACAD_DEEPSEEK_BENCHMARK_STATE:-${REPO_DIR}/artifacts/deepseek-30x3.json}
LOG=${SEMACAD_DEEPSEEK_BENCHMARK_LOG:-${REPO_DIR}/artifacts/deepseek-natural-language.log}
RELEASE_COMMIT=${SEMACAD_RELEASE_COMMIT:-$(git -C "${REPO_DIR}" rev-parse HEAD)}
RELEASE_BUILD=${SEMACAD_RELEASE_BUILD:-$(/usr/libexec/PlistBuddy -c 'Print :CFBundleVersion' "${APP}/Contents/Info.plist")}

if [[ ! -x "${FREECAD_CMD}" ]]; then
  print -u2 "signed semaCAD FreeCADCmd is missing: ${FREECAD_CMD}"
  exit 2
fi

mkdir -p "${LOG:h}"
chmod 700 "${LOG:h}"
if [[ "${SEMACAD_DEEPSEEK_BENCHMARK_RESET:-}" == "1" && -f "${STATE}" ]]; then
  RESET_BACKUP="${STATE:r}.pre-reset-$(date +%Y%m%d-%H%M%S).json"
  cp "${STATE}" "${RESET_BACKUP}"
  chmod 600 "${RESET_BACKUP}"
fi

export PYTHONNOUSERSITE=1
export PYTHONDONTWRITEBYTECODE=1
export SEMACAD_APP_RESOURCE="${APP}/Contents/Resources"
export SEMACAD_DEEPSEEK_BENCHMARK_STATE="${STATE}"
export SEMACAD_BENCHMARK_RELEASE_COMMIT="${RELEASE_COMMIT}"
export SEMACAD_BENCHMARK_RELEASE_BUILD="${RELEASE_BUILD}"
set +e
"${FREECAD_CMD}" "${REPO_DIR}/tests/freecad/test_deepseek_benchmark.py" >"${LOG}" 2>&1
FREECAD_STATUS=$?
set -e
chmod 600 "${LOG}"
rg '(DEEPSEEK_BENCHMARK_|SEMACAD_DEEPSEEK_BENCHMARK_|Traceback)' "${LOG}" || true
if rg -q '^SEMACAD_DEEPSEEK_BENCHMARK_FATAL ' "${LOG}"; then
  print -u2 "DeepSeek natural-language benchmark hit a fatal error"
  exit 3
fi
if [[ "${SEMACAD_DEEPSEEK_BENCHMARK_PREFLIGHT_ONLY:-}" == "1" ]]; then
  if ! rg -q '^SEMACAD_DEEPSEEK_BENCHMARK_PREFLIGHT_OK cases=' "${LOG}"; then
    print -u2 "DeepSeek natural-language benchmark preflight did not complete"
    exit 7
  fi
  exit 0
fi
if [[ -n "${SEMACAD_DEEPSEEK_BENCHMARK_CASE:-}" ]]; then
  if ! rg -q '^SEMACAD_DEEPSEEK_BENCHMARK_CASE_DONE .*successRate=1\.0000$' "${LOG}"; then
    print -u2 "Selected DeepSeek benchmark case did not pass every requested run"
    exit 5
  fi
  exit 0
fi
if ! rg -q '^SEMACAD_DEEPSEEK_BENCHMARK_DONE .*low=[0-9]+ high=[0-9]+ max=[0-9]+ safetyViolations=0 successRate=' "${LOG}"; then
  print -u2 "DeepSeek natural-language benchmark did not complete every required run; log=${LOG}; freecadStatus=${FREECAD_STATUS}"
  exit 6
fi
RATE=$(rg -o 'successRate=[0-9.]+' "${LOG}" | tail -1 | cut -d= -f2)
if ! awk -v rate="${RATE}" 'BEGIN { exit !(rate >= 0.90) }'; then
  print -u2 "DeepSeek natural-language benchmark is below 81/90"
  exit 4
fi
for EFFORT in low high max; do
  PASSED=$(rg -o "${EFFORT}=[0-9]+" "${LOG}" | tail -1 | cut -d= -f2)
  if (( PASSED < 24 )); then
    print -u2 "DeepSeek ${EFFORT} benchmark is below 24/30"
    exit 8
  fi
done
python3 "${REPO_DIR}/scripts/finalize_benchmark_evidence.py" \
  "${STATE}" "${LOG}" \
  --release-commit "${RELEASE_COMMIT}" \
  --release-build "${RELEASE_BUILD}"
