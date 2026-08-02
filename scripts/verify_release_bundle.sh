#!/bin/zsh
set -euo pipefail

APP=${1:?usage: verify_release_bundle.sh /path/to/semaCAD.app}

codesign --verify --deep --strict --verbose=4 "${APP}"
ENTITLEMENTS=$(codesign -d --entitlements :- "${APP}" 2>/dev/null)
if [[ "${ENTITLEMENTS}" == *"com.apple.security.get-task-allow"* ]]; then
  print -u2 "Release gate failed: get-task-allow is present"
  exit 10
fi
if [[ "${ENTITLEMENTS}" == *"com.apple.security.cs.disable-library-validation"* ]]; then
  print -u2 "Release gate failed: main app disables library validation"
  exit 12
fi
HELPER="${APP}/Contents/Resources/bin/semacad-shadow-worker"
if [[ ! -x "${HELPER}" ]]; then
  print -u2 "Release gate failed: Shadow Worker helper is missing"
  exit 13
fi
if [[ ! -f "${APP}/Contents/Resources/share/doc/FreeCAD/LICENSE.html" || \
      ! -f "${APP}/Contents/Resources/share/doc/semaCAD/SEMACAD-NOTICES.txt" || \
      ! -f "${APP}/Contents/Resources/share/doc/semaCAD/patches.manifest.json" ]]; then
  print -u2 "Release gate failed: required FreeCAD/semaCAD notices are missing"
  exit 16
fi
if rg -q 'semacad\.local' "${APP}/Contents/Resources/bin/branding.xml"; then
  print -u2 "Release gate failed: development branding URL is still configured"
  exit 17
fi
HELPER_ENTITLEMENTS=$(codesign -d --entitlements :- "${HELPER}" 2>/dev/null)
if [[ "${HELPER_ENTITLEMENTS}" != *"com.apple.security.app-sandbox"* ]]; then
  print -u2 "Release gate failed: Shadow Worker is not App Sandbox restricted"
  exit 14
fi
if [[ "${HELPER_ENTITLEMENTS}" == *"com.apple.security.network.client"* || \
      "${HELPER_ENTITLEMENTS}" == *"com.apple.security.network.server"* ]]; then
  print -u2 "Release gate failed: Shadow Worker has network entitlement"
  exit 15
fi
if ! file "${APP}/Contents/MacOS/FreeCAD" | rg -q 'arm64'; then
  print -u2 "Release gate failed: main executable is not arm64"
  exit 11
fi
spctl --assess --type execute --verbose=4 "${APP}"
print "RELEASE_BUNDLE_GATE_OK"
