#!/bin/zsh
set -euo pipefail

APP=${1:?usage: clean_test_bytecode.sh /path/to/semaCAD.app}
if [[ ! -d "${APP}" || "${APP:e:l}" != "app" ]]; then
  print -u2 "Input must be an existing application bundle"
  exit 2
fi

APP=${APP:A}
REPORT=$(mktemp -t semacad-codesign-report.XXXXXX)
trap 'find "${REPORT}" -maxdepth 0 -type f -delete' EXIT
codesign --verify --deep --strict --verbose=2 "${APP}" >"${REPORT}" 2>&1 || true

if rg -q '^(file missing|file modified): ' "${REPORT}"; then
  print -u2 "Test run modified or removed a sealed application resource"
  rg '^(file missing|file modified): ' "${REPORT}" >&2
  exit 3
fi

ADDED=0
while IFS= read -r ADDED_PATH; do
  [[ -z "${ADDED_PATH}" ]] && continue
  if [[ "${ADDED_PATH}" != "${APP}/"*.pyc ]]; then
    print -u2 "Test run added a non-bytecode application resource: ${ADDED_PATH}"
    exit 4
  fi
  find "${ADDED_PATH}" -maxdepth 0 -type f -delete
  (( ADDED += 1 ))
done < <(sed -n 's/^file added: //p' "${REPORT}")

find "${APP}" -depth -type d -name '__pycache__' -empty -delete
codesign --verify --deep --strict --verbose=2 "${APP}"
print "SEMACAD_TEST_BYTECODE_CLEANED count=${ADDED}"
