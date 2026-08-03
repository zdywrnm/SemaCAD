#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
APP=${1:?usage: sign_release.sh /path/to/semaCAD.app 'Developer ID Application: ...'}
IDENTITY=${2:?Developer ID Application identity is required}

if [[ "${IDENTITY}" != Developer\ ID\ Application:* ]]; then
  print -u2 "Release signing requires a Developer ID Application identity"
  exit 2
fi

"${REPO_DIR}/scripts/sign_macos_bundle.py" \
  "${APP}" \
  --identity "${IDENTITY}" \
  --main-entitlements "${REPO_DIR}/packaging/macos/release-main.entitlements" \
  --helper-entitlements "${REPO_DIR}/packaging/macos/release-shadow-worker.entitlements" \
  --release

"${REPO_DIR}/scripts/verify_release_bundle.sh" "${APP}" --pre-notarization
