#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
SOURCE_APP=${1:-/Applications/FreeCAD.app}
DESTINATION="${REPO_DIR}/dist/semaCAD.app"
RESOURCE_DIR="${DESTINATION}/Contents/Resources"
MODULE_DIR="${RESOURCE_DIR}/Mod/SemaCAD"

"${REPO_DIR}/scripts/verify_freecad_runtime.sh" "${SOURCE_APP}" --require-pristine

mkdir -p "${REPO_DIR}/dist"
if [[ -e "${DESTINATION}" ]]; then
  print -u2 "Refusing to overwrite existing development bundle: ${DESTINATION}"
  print -u2 "Move it aside or delete that exact build artifact, then run again."
  exit 5
fi

ditto "${SOURCE_APP}" "${DESTINATION}"
rsync -a --exclude='__pycache__' --exclude='*.pyc' \
  "${REPO_DIR}/src/workbench/Mod/SemaCAD/" "${MODULE_DIR}/"
mkdir -p "${MODULE_DIR}/vendor"
rsync -a --exclude='__pycache__' --exclude='*.pyc' \
  "${REPO_DIR}/src/semacad_core/" "${MODULE_DIR}/vendor/semacad_core/"
rsync -a --exclude='__pycache__' --exclude='*.pyc' \
  "${REPO_DIR}/src/semacad_freecad/" "${MODULE_DIR}/vendor/semacad_freecad/"
rsync -a --exclude='__pycache__' --exclude='*.pyc' \
  "${REPO_DIR}/src/semacad_agent/" "${MODULE_DIR}/vendor/semacad_agent/"
cp "${RESOURCE_DIR}/bin/freecadcmd" "${RESOURCE_DIR}/bin/semacad-shadow-worker"

cp "${REPO_DIR}/packaging/macos/branding.xml" "${RESOURCE_DIR}/bin/branding.xml"
cp "${REPO_DIR}/packaging/macos/semacad-user.cfg" "${RESOURCE_DIR}/semacad-user.cfg"
mkdir -p "${RESOURCE_DIR}/share/doc/semaCAD"
cp "${REPO_DIR}/packaging/notices/SEMACAD-NOTICES.txt" \
  "${RESOURCE_DIR}/share/doc/semaCAD/SEMACAD-NOTICES.txt"
cp "${REPO_DIR}/runtime/freecad.lock.json" \
  "${RESOURCE_DIR}/share/doc/semaCAD/freecad.lock.json"
cp "${REPO_DIR}/patches/manifest.json" \
  "${RESOURCE_DIR}/share/doc/semaCAD/patches.manifest.json"
mkdir -p "${RESOURCE_DIR}/share/semaCAD/schemas"
ditto "${REPO_DIR}/schemas" "${RESOURCE_DIR}/share/semaCAD/schemas"

LRELEASE="${SOURCE_APP}/Contents/Resources/lib/qt6/bin/lrelease"
if [[ -x "${LRELEASE}" ]]; then
  "${LRELEASE}" \
    "${MODULE_DIR}/Resources/translations/semaCAD_zh-CN.ts" \
    -qm "${MODULE_DIR}/Resources/translations/semaCAD_zh-CN.qm"
fi

PLIST="${DESTINATION}/Contents/Info.plist"
"${REPO_DIR}/scripts/build_icon.sh" \
  "${REPO_DIR}/src/workbench/Mod/SemaCAD/Resources/icons/semacad.svg" \
  "${RESOURCE_DIR}/semacad.icns"
/usr/libexec/PlistBuddy -c "Set :CFBundleName semaCAD" "${PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier com.semacad.desktop.dev" "${PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleIconFile semacad.icns" "${PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString 0.1.0-dev" "${PLIST}" || \
  /usr/libexec/PlistBuddy -c "Add :CFBundleShortVersionString string 0.1.0-dev" "${PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion 100" "${PLIST}"

# Modifying the bundle invalidates the upstream signature. Every nested Mach-O
# must be re-signed before the outer application. Development builds use an
# ad-hoc identity only; release signing uses the same inside-out implementation
# with a Developer ID identity and hardened runtime.
xattr -dr com.apple.quarantine "${DESTINATION}" 2>/dev/null || true
"${REPO_DIR}/scripts/sign_macos_bundle.py" \
  "${DESTINATION}" \
  --helper-entitlements "${REPO_DIR}/packaging/macos/release-shadow-worker.entitlements"

print "Built development bundle: ${DESTINATION}"
print "This bundle is not notarized and must not be distributed."
