#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
SOURCE_APP=${1:-/Applications/FreeCAD.app}
SIGN_IDENTITY=${2:-}
VERSION=${3:-}
BUILD_ID=${4:-}
CHANNEL=${5:-}
MINIMUM_SYSTEM=${6:-}
SPARKLE_PUBLIC_ED_KEY=${7:-}
DESTINATION="${REPO_DIR}/dist/semaCAD.app"
RESOURCE_DIR="${DESTINATION}/Contents/Resources"
MODULE_DIR="${RESOURCE_DIR}/Mod/SemaCAD"
HELPER_BUNDLE="${DESTINATION}/Contents/Helpers/SemaCADShadowWorker.app"
HELPER_EXECUTABLE="${HELPER_BUNDLE}/Contents/MacOS/semacad-shadow-worker"

if [[ -z "${SIGN_IDENTITY}" || -z "${VERSION}" || -z "${BUILD_ID}" || \
      -z "${CHANNEL}" || -z "${MINIMUM_SYSTEM}" || -z "${SPARKLE_PUBLIC_ED_KEY}" ]]; then
  print -u2 "usage: build_dev_app.sh /path/to/FreeCAD.app 'Apple Development: ...' version build channel minimum-system sparkle-public-ed-key"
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
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString ${VERSION}" "${PLIST}" || \
  /usr/libexec/PlistBuddy -c "Add :CFBundleShortVersionString string ${VERSION}" "${PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion ${BUILD_ID}" "${PLIST}"
/usr/libexec/PlistBuddy -c "Set :LSMinimumSystemVersion ${MINIMUM_SYSTEM}" "${PLIST}" || \
  /usr/libexec/PlistBuddy -c "Add :LSMinimumSystemVersion string ${MINIMUM_SYSTEM}" "${PLIST}"
/usr/libexec/PlistBuddy -c "Add :SemaCADChannel string ${CHANNEL}" "${PLIST}" || \
  /usr/libexec/PlistBuddy -c "Set :SemaCADChannel ${CHANNEL}" "${PLIST}"
/usr/libexec/PlistBuddy -c "Add :SUFeedURL string https://zdywrnm.github.io/SemaCAD/appcast-beta.xml" "${PLIST}" || \
  /usr/libexec/PlistBuddy -c "Set :SUFeedURL https://zdywrnm.github.io/SemaCAD/appcast-beta.xml" "${PLIST}"
/usr/libexec/PlistBuddy -c "Add :SUPublicEDKey string ${SPARKLE_PUBLIC_ED_KEY}" "${PLIST}" || \
  /usr/libexec/PlistBuddy -c "Set :SUPublicEDKey ${SPARKLE_PUBLIC_ED_KEY}" "${PLIST}"
for ENTRY in \
  'SUEnableAutomaticChecks bool YES' \
  'SUScheduledCheckInterval integer 86400' \
  'SUAutomaticallyUpdate bool NO' \
  'SUAllowsAutomaticUpdates bool NO' \
  'SUEnableSystemProfiling bool NO' \
  'SUEnableJavaScript bool NO' \
  'SUVerifyUpdateBeforeExtraction bool YES' \
  'SURequireSignedFeed bool YES' \
  'SURelaunchHostBundle bool YES' \
  'SUSignedFeedFailureExpirationInterval integer 0'; do
  KEY=${ENTRY%% *}
  REST=${ENTRY#* }
  TYPE=${REST%% *}
  VALUE=${REST#* }
  /usr/libexec/PlistBuddy -c "Add :${KEY} ${TYPE} ${VALUE}" "${PLIST}" || \
    /usr/libexec/PlistBuddy -c "Set :${KEY} ${VALUE}" "${PLIST}"
done

# Disable bytecode before the embedded Python interpreter starts. Setting
# sys.dont_write_bytecode in the workbench is too late for stdlib imports that
# occur during process bootstrap and would invalidate the signed resource seal.
/usr/libexec/PlistBuddy -c "Delete :LSEnvironment" "${PLIST}" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Add :LSEnvironment dict" "${PLIST}"
/usr/libexec/PlistBuddy -c "Add :LSEnvironment:PYTHONDONTWRITEBYTECODE string 1" "${PLIST}"

# The upstream launcher transfers control to Contents/Resources/bin/freecad,
# so macOS exposes that directory as NSBundle.mainBundle at runtime. Sparkle's
# explicit update target remains the outer semaCAD.app, while this signed mirror
# gives the running process its own valid identity, version, and user agent.
PROCESS_PLIST="${RESOURCE_DIR}/bin/Info.plist"
cp "${PLIST}" "${PROCESS_PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleExecutable freecad" "${PROCESS_PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier com.semacad.desktop.dev.runtime" "${PROCESS_PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleName semaCAD Runtime" "${PROCESS_PLIST}"
/usr/libexec/PlistBuddy -c "Add :CFBundleDisplayName string semaCAD Runtime" "${PROCESS_PLIST}" || \
  /usr/libexec/PlistBuddy -c "Set :CFBundleDisplayName semaCAD Runtime" "${PROCESS_PLIST}"

HELPER_PLIST="${HELPER_BUNDLE}/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString ${VERSION}" "${HELPER_PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion ${BUILD_ID}" "${HELPER_PLIST}"
/usr/libexec/PlistBuddy -c "Set :LSMinimumSystemVersion ${MINIMUM_SYSTEM}" "${HELPER_PLIST}"

"${REPO_DIR}/scripts/embed_sparkle.sh" "${DESTINATION}"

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
