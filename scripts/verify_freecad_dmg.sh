#!/bin/zsh
set -euo pipefail

DMG=${1:?usage: verify_freecad_dmg.sh /path/to/FreeCAD_1.1.3-macOS-arm64-py311.dmg}
EXPECTED=f5c0ece7cd7c932466d6effadc0fc6e179b0538a9d9a6a77a6769eae3af2667c
ACTUAL=$(shasum -a 256 "${DMG}" | awk '{print $1}')
if [[ "${ACTUAL}" != "${EXPECTED}" ]]; then
  print -u2 "FreeCAD DMG SHA-256 mismatch"
  exit 2
fi
print "FREECAD_DMG_OK sha256=${ACTUAL}"
