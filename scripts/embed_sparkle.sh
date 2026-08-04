#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
APP=${1:?usage: embed_sparkle.sh /path/to/semaCAD.app}

if [[ ! -d "${APP}" || "${APP:e:l}" != "app" ]]; then
  print -u2 "Input must be an existing application bundle"
  exit 2
fi

SOURCE_FRAMEWORK=$("${REPO_DIR}/scripts/fetch_sparkle.sh")
FRAMEWORKS_DIR="${APP}/Contents/Frameworks"
DESTINATION_FRAMEWORK="${FRAMEWORKS_DIR}/Sparkle.framework"
BRIDGE="${FRAMEWORKS_DIR}/libSemaCADUpdater.dylib"
if [[ -e "${DESTINATION_FRAMEWORK}" || -e "${BRIDGE}" ]]; then
  print -u2 "Refusing to overwrite an existing Sparkle integration in ${APP}"
  exit 3
fi

mkdir -p "${FRAMEWORKS_DIR}"
ditto "${SOURCE_FRAMEWORK}" "${DESTINATION_FRAMEWORK}"

# semaCAD is not sandboxed and does not grant update authority to XPC helpers.
# Sparkle's supported non-sandbox topology uses Autoupdate and Updater.app only.
XPC_SERVICES="${DESTINATION_FRAMEWORK}/Versions/B/XPCServices"
if [[ -d "${XPC_SERVICES}" ]]; then
  find "${XPC_SERVICES}" -depth -delete
fi
# The framework root also contains a convenience symlink to that directory.
# Remove it so no authority-looking XPC placeholder remains in the
# non-sandboxed application bundle.
rm -f "${DESTINATION_FRAMEWORK}/XPCServices"

xcrun clang++ \
  -std=c++17 \
  -fobjc-arc \
  -dynamiclib \
  -arch arm64 \
  -mmacosx-version-min=26.0 \
  -I"${REPO_DIR}/native/updater" \
  -F"${FRAMEWORKS_DIR}" \
  -framework AppKit \
  -framework Sparkle \
  -Wl,-rpath,@loader_path \
  -Wl,-install_name,@rpath/libSemaCADUpdater.dylib \
  "${REPO_DIR}/native/updater/semacad_updater.mm" \
  -o "${BRIDGE}"

if [[ -e "${DESTINATION_FRAMEWORK}/XPCServices" ]] || \
   find "${DESTINATION_FRAMEWORK}" -type d \( -name Installer.xpc -o -name Downloader.xpc \) -print -quit | grep -q .; then
  print -u2 "Sparkle XPC services were not removed"
  exit 4
fi
otool -L "${BRIDGE}" | grep -F '@rpath/Sparkle.framework/' >/dev/null
print "Embedded verified Sparkle 2.9.5 and semaCAD updater bridge"
