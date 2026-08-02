#!/bin/zsh
set -euo pipefail

SOURCE_SVG=${1:?usage: build_icon.sh source.svg destination.icns}
DESTINATION=${2:?usage: build_icon.sh source.svg destination.icns}
TEMP_ROOT=$(mktemp -d -t semacad-icon.XXXXXX)
ICONSET="${TEMP_ROOT}/semaCAD.iconset"
mkdir -p "${ICONSET}"
trap 'rm -rf "${TEMP_ROOT}"' EXIT

qlmanage -t -s 1024 -o "${TEMP_ROOT}" "${SOURCE_SVG}" >/dev/null 2>&1
BASE_PNG="${TEMP_ROOT}/$(basename "${SOURCE_SVG}").png"
if [[ ! -f "${BASE_PNG}" ]]; then
  print -u2 "Failed to render semaCAD SVG"
  exit 2
fi

sips -z 16 16 "${BASE_PNG}" --out "${ICONSET}/icon_16x16.png" >/dev/null
sips -z 32 32 "${BASE_PNG}" --out "${ICONSET}/icon_16x16@2x.png" >/dev/null
sips -z 32 32 "${BASE_PNG}" --out "${ICONSET}/icon_32x32.png" >/dev/null
sips -z 64 64 "${BASE_PNG}" --out "${ICONSET}/icon_32x32@2x.png" >/dev/null
sips -z 128 128 "${BASE_PNG}" --out "${ICONSET}/icon_128x128.png" >/dev/null
sips -z 256 256 "${BASE_PNG}" --out "${ICONSET}/icon_128x128@2x.png" >/dev/null
sips -z 256 256 "${BASE_PNG}" --out "${ICONSET}/icon_256x256.png" >/dev/null
sips -z 512 512 "${BASE_PNG}" --out "${ICONSET}/icon_256x256@2x.png" >/dev/null
sips -z 512 512 "${BASE_PNG}" --out "${ICONSET}/icon_512x512.png" >/dev/null
cp "${BASE_PNG}" "${ICONSET}/icon_512x512@2x.png"
mkdir -p "$(dirname "${DESTINATION}")"
iconutil -c icns "${ICONSET}" -o "${DESTINATION}"
