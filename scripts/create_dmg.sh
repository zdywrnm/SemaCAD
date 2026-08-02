#!/bin/zsh
set -euo pipefail

APP=${1:?usage: create_dmg.sh /path/to/semaCAD.app /path/to/semaCAD.dmg}
DMG=${2:?output DMG path is required}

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
