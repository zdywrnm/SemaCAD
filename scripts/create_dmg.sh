#!/bin/zsh
set -euo pipefail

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

STAGING=$(mktemp -d -t semacad-dmg.XXXXXX)
trap 'rm -rf "${STAGING}"' EXIT
ditto "${APP}" "${STAGING}/semaCAD.app"
ln -s /Applications "${STAGING}/Applications"
hdiutil create \
  -volname "semaCAD" \
  -srcfolder "${STAGING}" \
  -format UDZO \
  -imagekey zlib-level=9 \
  "${DMG}"

# Sign the final distribution container before notarization. Stapling changes
# the DMG again, but the Developer ID signature remains the Gatekeeper primary
# signature that binds the notarization ticket to this exact image.
codesign --force --timestamp --sign "${IDENTITY}" "${DMG}"
codesign --verify --verbose=2 "${DMG}"
