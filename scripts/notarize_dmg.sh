#!/bin/zsh
set -euo pipefail

DMG=${1:?usage: notarize_dmg.sh /path/to/semaCAD.dmg keychain-profile}
KEYCHAIN_PROFILE=${2:?notarytool keychain profile is required}

if [[ ! -f "${DMG}" || "${DMG:e:l}" != "dmg" ]]; then
  print -u2 "Notarization input must be an existing DMG"
  exit 2
fi

xcrun notarytool submit "${DMG}" --keychain-profile "${KEYCHAIN_PROFILE}" --wait
xcrun stapler staple "${DMG}"
xcrun stapler validate "${DMG}"
spctl --assess --type open --context context:primary-signature --verbose=4 "${DMG}"
