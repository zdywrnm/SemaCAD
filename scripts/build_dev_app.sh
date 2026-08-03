#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
SOURCE_APP=${1:-/Applications/FreeCAD.app}
SIGN_IDENTITY=${2:-}
DESTINATION="${REPO_DIR}/dist/semaCAD.app"
RESOURCE_DIR="${DESTINATION}/Contents/Resources"
MODULE_DIR="${RESOURCE_DIR}/Mod/SemaCAD"
HELPER_BUNDLE="${DESTINATION}/Contents/Helpers/SemaCADShadowWorker.app"
HELPER_EXECUTABLE="${HELPER_BUNDLE}/Contents/MacOS/semacad-shadow-worker"

if [[ -z "${SIGN_IDENTITY}" ]]; then
  print -u2 "usage: build_dev_app.sh /path/to/FreeCAD.app 'Apple Development: ...'"
  print -u2 "A certificate-backed signature is required for App Sandbox on macOS."
  exit 2
fi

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

mkdir -p "${HELPER_BUNDLE}/Contents/MacOS"
cp "${REPO_DIR}/packaging/macos/shadow-helper-Info.plist" \
  "${HELPER_BUNDLE}/Contents/Info.plist"
cp "${RESOURCE_DIR}/bin/freecadcmd" "${HELPER_EXECUTABLE}"
install_name_tool -add_rpath @executable_path/../../../../Resources/lib \
  "${HELPER_EXECUTABLE}"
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
mkdir -p "${RESOURCE_DIR}/share/semaCAD/branding"
cp "${REPO_DIR}/packaging/macos/assets/semacad-splash.png" \
  "${RESOURCE_DIR}/share/semaCAD/branding/semacad-splash.png"

LRELEASE="${SOURCE_APP}/Contents/Resources/lib/qt6/bin/lrelease"
if [[ -x "${LRELEASE}" ]]; then
  "${LRELEASE}" \
    "${MODULE_DIR}/Resources/translations/semaCAD_zh-CN.ts" \
    -qm "${MODULE_DIR}/Resources/translations/semaCAD_zh-CN.qm"
fi

PLIST="${DESTINATION}/Contents/Info.plist"
"${REPO_DIR}/scripts/build_icon.sh" \
  "${REPO_DIR}/packaging/macos/assets/semacad-app-icon.png" \
  "${RESOURCE_DIR}/semacad.icns"
/usr/libexec/PlistBuddy -c "Set :CFBundleName semaCAD" "${PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier com.semacad.desktop.dev" "${PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleIconFile semacad.icns" "${PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString 0.1.0-dev" "${PLIST}" || \
  /usr/libexec/PlistBuddy -c "Add :CFBundleShortVersionString string 0.1.0-dev" "${PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion 100" "${PLIST}"

# App Sandbox rejects ad-hoc helper signatures.  Development builds therefore
# require an Apple Development identity and use the same inside-out, hardened
# signing topology as release builds (without a secure timestamp or notarization).
# The signer creates the helper's APFS-cloned runtime view only after signing
# the source Mach-O files. App Sandbox requires distinct code-object inodes;
# clonefile keeps copy-on-write storage without the hard-link loader conflict.
xattr -dr com.apple.quarantine "${DESTINATION}" 2>/dev/null || true
"${REPO_DIR}/scripts/sign_macos_bundle.py" \
  "${DESTINATION}" \
  --identity "${SIGN_IDENTITY}" \
  --main-entitlements "${REPO_DIR}/packaging/macos/release-main.entitlements" \
  --hardened-runtime \
  --helper-entitlements "${REPO_DIR}/packaging/macos/release-shadow-worker.entitlements"

print "Built development bundle: ${DESTINATION}"
print "This bundle is not notarized and must not be distributed."
