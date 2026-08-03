#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
APP=${1:?usage: sign_release.sh /path/to/semaCAD.app 'Developer ID Application: ...'}
IDENTITY=${2:?Developer ID Application identity is required}
VERSION=${3:-0.1.0}
BUILD=${4:-100}

if [[ "${IDENTITY}" != Developer\ ID\ Application:* ]]; then
  print -u2 "Release signing requires a Developer ID Application identity"
  exit 2
fi

if [[ "${VERSION}" != <->.<->.<-> || "${BUILD}" != <-> ]]; then
  print -u2 "Release version must be numeric x.y.z and build must be numeric"
  exit 3
fi

PLIST="${APP}/Contents/Info.plist"
HELPER_PLIST="${APP}/Contents/Helpers/SemaCADShadowWorker.app/Contents/Info.plist"
BRANDING="${APP}/Contents/Resources/bin/branding.xml"
if [[ ! -f "${PLIST}" || ! -f "${HELPER_PLIST}" || ! -d "${BRANDING:h}" ]]; then
  print -u2 "Release bundle metadata is incomplete"
  exit 4
fi

/usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier com.semacad.desktop" "${PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString ${VERSION}" "${PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion ${BUILD}" "${PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier com.semacad.desktop.shadow-worker" "${HELPER_PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString ${VERSION}" "${HELPER_PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion ${BUILD}" "${HELPER_PLIST}"
cp "${REPO_DIR}/packaging/macos/branding.xml" "${BRANDING}"

"${REPO_DIR}/scripts/sign_macos_bundle.py" \
  "${APP}" \
  --identity "${IDENTITY}" \
  --main-entitlements "${REPO_DIR}/packaging/macos/release-main.entitlements" \
  --helper-entitlements "${REPO_DIR}/packaging/macos/release-shadow-worker.entitlements" \
  --release

"${REPO_DIR}/scripts/verify_release_bundle.sh" "${APP}" --pre-notarization
