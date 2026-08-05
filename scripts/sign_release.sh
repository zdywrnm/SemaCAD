#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
APP=${1:?usage: sign_release.sh /path/to/semaCAD.app 'Developer ID Application: ...'}
IDENTITY=${2:?Developer ID Application identity is required}
VERSION=${3:?version is required}
BUILD=${4:?build is required}
CHANNEL=${5:?channel is required}
MINIMUM_SYSTEM=${6:?minimum system is required}
SPARKLE_PUBLIC_ED_KEY=${7:?Sparkle public EdDSA key is required}

if [[ "${IDENTITY}" != Developer\ ID\ Application:* ]]; then
  print -u2 "Release signing requires a Developer ID Application identity"
  exit 2
fi

if [[ "${VERSION}" != "0.2.0" || "${BUILD}" != <-> || ${#BUILD} -ne 10 || \
      "${CHANNEL}" != "beta" || "${MINIMUM_SYSTEM}" != "26.0" ]]; then
  print -u2 "Beta 1 requires version=0.2.0, YYYYMMDDNN build, channel=beta, minimum-system=26.0"
  exit 3
fi

PLIST="${APP}/Contents/Info.plist"
PROCESS_PLIST="${APP}/Contents/Resources/bin/Info.plist"
HELPER_PLIST="${APP}/Contents/Helpers/SemaCADShadowWorker.app/Contents/Info.plist"
BRANDING="${APP}/Contents/Resources/bin/branding.xml"
if [[ ! -f "${PLIST}" || ! -f "${PROCESS_PLIST}" || \
      ! -f "${HELPER_PLIST}" || ! -d "${BRANDING:h}" ]]; then
  print -u2 "Release bundle metadata is incomplete"
  exit 4
fi

# Development signing leaves all embedded runtime trees immutable. Restore
# owner write permission only for this controlled promotion pass; the signer
# removes it again before applying the final helper and outer resource seals.
chmod -R u+w "${APP}/Contents/Resources"
for RUNTIME_DIRECTORY in lib Mod Ext share; do
  HELPER_RUNTIME="${APP}/Contents/Helpers/SemaCADShadowWorker.app/Contents/${RUNTIME_DIRECTORY}"
  if [[ -d "${HELPER_RUNTIME}" ]]; then
    chmod -R u+w "${HELPER_RUNTIME}"
  fi
done

/usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier com.semacad.desktop" "${PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString ${VERSION}" "${PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion ${BUILD}" "${PLIST}"
/usr/libexec/PlistBuddy -c "Set :LSMinimumSystemVersion ${MINIMUM_SYSTEM}" "${PLIST}"
/usr/libexec/PlistBuddy -c "Set :SemaCADChannel ${CHANNEL}" "${PLIST}"
/usr/libexec/PlistBuddy -c "Set :SUFeedURL https://zdywrnm.github.io/SemaCAD/appcast-beta.xml" "${PLIST}"
/usr/libexec/PlistBuddy -c "Set :SUPublicEDKey ${SPARKLE_PUBLIC_ED_KEY}" "${PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleExecutable freecad" "${PROCESS_PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier com.semacad.desktop.runtime" "${PROCESS_PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleName semaCAD Runtime" "${PROCESS_PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString ${VERSION}" "${PROCESS_PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion ${BUILD}" "${PROCESS_PLIST}"
/usr/libexec/PlistBuddy -c "Set :LSMinimumSystemVersion ${MINIMUM_SYSTEM}" "${PROCESS_PLIST}"
/usr/libexec/PlistBuddy -c "Set :SemaCADChannel ${CHANNEL}" "${PROCESS_PLIST}"
/usr/libexec/PlistBuddy -c "Set :SUFeedURL https://zdywrnm.github.io/SemaCAD/appcast-beta.xml" "${PROCESS_PLIST}"
/usr/libexec/PlistBuddy -c "Set :SUPublicEDKey ${SPARKLE_PUBLIC_ED_KEY}" "${PROCESS_PLIST}"
for TARGET_PLIST in "${PLIST}" "${PROCESS_PLIST}"; do
  /usr/libexec/PlistBuddy -c "Add :SURelaunchHostBundle bool YES" "${TARGET_PLIST}" 2>/dev/null || \
    /usr/libexec/PlistBuddy -c "Set :SURelaunchHostBundle YES" "${TARGET_PLIST}"
  /usr/libexec/PlistBuddy -c "Delete :LSEnvironment" "${TARGET_PLIST}" 2>/dev/null || true
  /usr/libexec/PlistBuddy -c "Add :LSEnvironment dict" "${TARGET_PLIST}"
  /usr/libexec/PlistBuddy \
    -c "Add :LSEnvironment:PYTHONDONTWRITEBYTECODE string 1" "${TARGET_PLIST}"
done
/usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier com.semacad.desktop.shadow-worker" "${HELPER_PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString ${VERSION}" "${HELPER_PLIST}"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion ${BUILD}" "${HELPER_PLIST}"
/usr/libexec/PlistBuddy -c "Set :LSMinimumSystemVersion ${MINIMUM_SYSTEM}" "${HELPER_PLIST}"
cp "${REPO_DIR}/packaging/macos/branding.xml" "${BRANDING}"

if [[ ! -d "${APP}/Contents/Frameworks/Sparkle.framework" || \
      ! -f "${APP}/Contents/Frameworks/libSemaCADUpdater.dylib" ]]; then
  print -u2 "Release bundle is missing Sparkle 2.9.5 or the semaCAD updater bridge"
  exit 5
fi
if find "${APP}/Contents/Frameworks/Sparkle.framework" -type d \
    \( -name Installer.xpc -o -name Downloader.xpc \) -print -quit | grep -q .; then
  print -u2 "Release bundle must not contain Sparkle Installer/Downloader XPC services"
  exit 6
fi

"${REPO_DIR}/scripts/sign_macos_bundle.py" \
  "${APP}" \
  --identity "${IDENTITY}" \
  --main-entitlements "${REPO_DIR}/packaging/macos/release-main.entitlements" \
  --helper-entitlements "${REPO_DIR}/packaging/macos/release-shadow-worker.entitlements" \
  --release

"${REPO_DIR}/scripts/verify_release_bundle.sh" "${APP}" --pre-notarization
