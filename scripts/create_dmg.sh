#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
APP=${1:?usage: create_dmg.sh /path/to/semaCAD.app /path/to/semaCAD.dmg 'Developer ID Application: ...'}
DMG=${2:?output DMG path is required}
IDENTITY=${3:?Developer ID Application identity is required}

if [[ "${IDENTITY}" != Developer\ ID\ Application:* ]]; then
  print -u2 "DMG signing requires a Developer ID Application identity"
  exit 2
fi

if [[ ! -d "${APP}" || "${APP:e:l}" != "app" ]]; then
  print -u2 "Input must be an existing application bundle"
  exit 2
fi
if [[ -e "${DMG}" ]]; then
  print -u2 "Refusing to overwrite existing DMG: ${DMG}"
  exit 3
fi

PLIST="${APP}/Contents/Info.plist"
VERSION=$(/usr/libexec/PlistBuddy -c "Print :CFBundleShortVersionString" "${PLIST}")
MINIMUM_SYSTEM=$(/usr/libexec/PlistBuddy -c "Print :LSMinimumSystemVersion" "${PLIST}")
EXPECTED_NAME="semaCAD-${VERSION}-beta.1-macOS26-arm64.dmg"
if [[ "${DMG:t}" != "${EXPECTED_NAME}" || "${MINIMUM_SYSTEM}" != "26.0" ]]; then
  print -u2 "DMG must be named ${EXPECTED_NAME} and target macOS 26.0"
  exit 4
fi

# Never package an App whose signed resource seal has already been mutated.
"${SCRIPT_DIR}/verify_release_bundle.sh" "${APP}" --pre-notarization

STAGING=$(mktemp -d -t semacad-dmg.XXXXXX)
cleanup_staging() {
  # Release resources are intentionally read-only. Restore write permission
  # only inside the exact mktemp directory so cleanup remains quiet and
  # complete without weakening the source App bundle.
  if [[ -d "${STAGING}" ]]; then
    chmod -R u+w "${STAGING}" 2>/dev/null || true
    rm -rf "${STAGING}"
  fi
}
trap cleanup_staging EXIT
ditto "${APP}" "${STAGING}/semaCAD.app"
codesign --verify --deep --strict --verbose=4 "${STAGING}/semaCAD.app"
ln -s /Applications "${STAGING}/Applications"
hdiutil create \
  -volname "semaCAD ${VERSION} Beta 1" \
  -srcfolder "${STAGING}" \
  -format UDZO \
  -imagekey zlib-level=9 \
  "${DMG}"

# Sign the final distribution container before notarization. Stapling changes
# the DMG again, but the Developer ID signature remains the Gatekeeper primary
# signature that binds the notarization ticket to this exact image.
codesign --force --timestamp --sign "${IDENTITY}" "${DMG}"
codesign --verify --verbose=2 "${DMG}"
