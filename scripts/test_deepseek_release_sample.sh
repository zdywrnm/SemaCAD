#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
APP=${1:-${REPO_DIR}/dist/semaCAD.app}
APP=${APP:A}
SELECTION=${REPO_DIR}/benchmarks/release_representative.v1.json
STATE=${SEMACAD_DEEPSEEK_RELEASE_STATE:-${REPO_DIR}/artifacts/deepseek-representative-9.json}
LOG=${SEMACAD_DEEPSEEK_RELEASE_LOG:-${REPO_DIR}/artifacts/deepseek-representative-9.log}
RELEASE_COMMIT=${SEMACAD_RELEASE_COMMIT:-$(git -C "${REPO_DIR}" rev-parse HEAD)}
RELEASE_BUILD=${SEMACAD_RELEASE_BUILD:-$(/usr/libexec/PlistBuddy -c 'Print :CFBundleVersion' "${APP}/Contents/Info.plist")}

mkdir -p "${LOG:h}"
chmod 700 "${LOG:h}"
if [[ -f "${STATE}" ]]; then
  RESET_BACKUP="${STATE:r}.pre-reset-$(date +%Y%m%d-%H%M%S).json"
  cp "${STATE}" "${RESET_BACKUP}"
  chmod 600 "${RESET_BACKUP}"
fi
: >"${LOG}"
chmod 600 "${LOG}"

RUN_INDEX=0
while IFS=$'\t' read -r CASE_ID EFFORT; do
  RUN_INDEX=$((RUN_INDEX + 1))
  CASE_LOG=$(mktemp -t semacad-representative-case.XXXXXX)
  RESET_VALUE=0
  if (( RUN_INDEX == 1 )); then
    RESET_VALUE=1
  fi
  set +e
  SEMACAD_DEEPSEEK_BENCHMARK_CASE="${CASE_ID}" \
  SEMACAD_DEEPSEEK_BENCHMARK_EFFORT="${EFFORT}" \
  SEMACAD_DEEPSEEK_BENCHMARK_RESET="${RESET_VALUE}" \
  SEMACAD_DEEPSEEK_BENCHMARK_STATE="${STATE}" \
  SEMACAD_DEEPSEEK_BENCHMARK_LOG="${CASE_LOG}" \
  SEMACAD_RELEASE_COMMIT="${RELEASE_COMMIT}" \
  SEMACAD_RELEASE_BUILD="${RELEASE_BUILD}" \
  SEMACAD_BENCHMARK_RELEASE_COMMIT="${RELEASE_COMMIT}" \
  SEMACAD_BENCHMARK_RELEASE_BUILD="${RELEASE_BUILD}" \
    "${REPO_DIR}/scripts/test_deepseek_benchmark.sh" "${APP}"
  CASE_STATUS=$?
  set -e
  print "SEMACAD_REPRESENTATIVE_RUN case=${CASE_ID} effort=${EFFORT} exit=${CASE_STATUS}" >>"${LOG}"
  rg '(DEEPSEEK_BENCHMARK_|SEMACAD_DEEPSEEK_BENCHMARK_|Traceback)' "${CASE_LOG}" >>"${LOG}" || true
  find "${CASE_LOG}" -delete
done < <(python3 - "${SELECTION}" <<'PY'
import json
import sys

raw = json.load(open(sys.argv[1], encoding="utf-8"))
for item in raw["runs"]:
    print(f"{item['caseId']}\t{item['effort']}")
PY
)

python3 "${REPO_DIR}/scripts/finalize_benchmark_evidence.py" \
  "${STATE}" "${LOG}" \
  --release-commit "${RELEASE_COMMIT}" \
  --release-build "${RELEASE_BUILD}" \
  --release-profile representative-9-v1 \
  --selection-file "${SELECTION}"

PYTHONPATH="${REPO_DIR}" python3 - "${STATE}" "${RELEASE_COMMIT}" "${RELEASE_BUILD}" <<'PY'
import sys
from pathlib import Path

from scripts.verify_beta_evidence import verify_benchmark

verify_benchmark(
    Path(sys.argv[1]),
    expected_commit=sys.argv[2],
    expected_build=sys.argv[3],
)
print("SEMACAD_REPRESENTATIVE_MODELING_GATE_OK passed>=8/9 safetyViolations=0")
PY
