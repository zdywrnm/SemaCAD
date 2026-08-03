#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
APP=${1:-${REPO_DIR}/dist/semaCAD.app}
HELPER="${APP}/Contents/Helpers/SemaCADShadowWorker.app/Contents/MacOS/semacad-shadow-worker"

if [[ ! -x "${HELPER}" ]]; then
  print -u2 "Shadow Worker helper is missing: ${HELPER}"
  exit 2
fi
ENTITLEMENTS=$(codesign -d --entitlements :- "${HELPER}" 2>/dev/null)
if [[ "${ENTITLEMENTS}" != *"com.apple.security.app-sandbox"* ]]; then
  print -u2 "Shadow Worker does not carry the App Sandbox entitlement"
  exit 3
fi
if [[ "${ENTITLEMENTS}" == *"com.apple.security.network.client"* || \
      "${ENTITLEMENTS}" == *"com.apple.security.network.server"* ]]; then
  print -u2 "Shadow Worker unexpectedly carries a network entitlement"
  exit 4
fi

export SEMACAD_SHADOW_EXECUTABLE="${HELPER}"
export SEMACAD_SHADOW_MODULE_ROOT="${APP}/Contents/Helpers/SemaCADShadowWorker.app/Contents/Mod/SemaCAD/vendor"
"${REPO_DIR}/scripts/test_freecad.sh" /Applications/FreeCAD.app
print "SHADOW_SANDBOX_RECOMPUTE_OK"
