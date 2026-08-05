#!/bin/zsh
set -euo pipefail

APP=${1:?usage: verify_release_bundle.sh /path/to/semaCAD.app [--pre-notarization]}
MODE=${2:-final}
if [[ "${MODE}" != "final" && "${MODE}" != "--pre-notarization" ]]; then
  print -u2 "usage: verify_release_bundle.sh /path/to/semaCAD.app [--pre-notarization]"
  exit 2
fi

codesign --verify --deep --strict --verbose=4 "${APP}"
SIGN_DETAILS=$(codesign -dv --verbose=4 "${APP}" 2>&1)
if [[ "${SIGN_DETAILS}" != *"Authority=Developer ID Application:"* ]]; then
  print -u2 "Release gate failed: app is not signed with Developer ID Application"
  exit 18
fi
if [[ "${SIGN_DETAILS}" != *"Runtime Version="* ]]; then
  print -u2 "Release gate failed: Hardened Runtime is not enabled"
  exit 19
fi
if [[ "${SIGN_DETAILS}" != *"Timestamp="* || "${SIGN_DETAILS}" == *"Timestamp=none"* ]]; then
  print -u2 "Release gate failed: secure timestamp is missing"
  exit 20
fi
PLIST="${APP}/Contents/Info.plist"
RUNTIME_BUNDLE="${APP}/Contents/Resources/bin"
RUNTIME_EXECUTABLE="${RUNTIME_BUNDLE}/freecad"
PROCESS_PLIST="${APP}/Contents/Resources/bin/Info.plist"
BUNDLE_ID=$(/usr/libexec/PlistBuddy -c "Print :CFBundleIdentifier" "${PLIST}")
BUNDLE_VERSION=$(/usr/libexec/PlistBuddy -c "Print :CFBundleShortVersionString" "${PLIST}")
BUILD_ID=$(/usr/libexec/PlistBuddy -c "Print :CFBundleVersion" "${PLIST}")
MINIMUM_SYSTEM=$(/usr/libexec/PlistBuddy -c "Print :LSMinimumSystemVersion" "${PLIST}")
CHANNEL=$(/usr/libexec/PlistBuddy -c "Print :SemaCADChannel" "${PLIST}")
if [[ "${BUNDLE_ID}" != "com.semacad.desktop" ]]; then
  print -u2 "Release gate failed: bundle identifier is not com.semacad.desktop"
  exit 24
fi
if [[ "${BUNDLE_VERSION}" != "0.2.0" ]]; then
  print -u2 "Release gate failed: bundle version is not 0.2.0"
  exit 25
fi
if [[ "${BUILD_ID}" != <-> || ${#BUILD_ID} -ne 10 ]]; then
  print -u2 "Release gate failed: build is not YYYYMMDDNN"
  exit 27
fi
if [[ "${MINIMUM_SYSTEM}" != "26.0" || "${CHANNEL}" != "beta" ]]; then
  print -u2 "Release gate failed: Beta 1 must be macOS 26.0 channel beta"
  exit 28
fi
if [[ ! -f "${PROCESS_PLIST}" ]] || \
   ! /usr/libexec/PlistBuddy -c "Print :CFBundleIdentifier" "${PROCESS_PLIST}" | \
      rg -qx 'com\.semacad\.desktop\.runtime' || \
   ! /usr/libexec/PlistBuddy -c "Print :CFBundleExecutable" "${PROCESS_PLIST}" | \
      rg -qx 'freecad' || \
   ! /usr/libexec/PlistBuddy -c "Print :CFBundleVersion" "${PROCESS_PLIST}" | \
      rg -qx "${BUILD_ID}"; then
  print -u2 "Release gate failed: semaCAD runtime bundle metadata is invalid"
  exit 38
fi
if ! codesign --verify --strict --verbose=2 "${RUNTIME_BUNDLE}" || \
   ! codesign --verify --strict --verbose=2 "${RUNTIME_EXECUTABLE}"; then
  print -u2 "Release gate failed: semaCAD runtime process bundle seal is invalid"
  exit 41
fi
RUNTIME_SIGN_DETAILS=$(codesign -dv --verbose=4 "${RUNTIME_EXECUTABLE}" 2>&1)
if [[ "${RUNTIME_SIGN_DETAILS}" != *"Identifier=com.semacad.desktop.runtime"* || \
      "${RUNTIME_SIGN_DETAILS}" != *"Authority=Developer ID Application:"* || \
      "${RUNTIME_SIGN_DETAILS}" != *"Runtime Version="* || \
      "${RUNTIME_SIGN_DETAILS}" != *"Timestamp="* || \
      "${RUNTIME_SIGN_DETAILS}" == *"Timestamp=none"* ]]; then
  print -u2 "Release gate failed: semaCAD runtime process signature is invalid"
  exit 42
fi
for TARGET_PLIST in "${PLIST}" "${PROCESS_PLIST}"; do
  if ! /usr/libexec/PlistBuddy \
      -c "Print :SURelaunchHostBundle" "${TARGET_PLIST}" | \
      tr '[:upper:]' '[:lower:]' | rg -qx 'true'; then
    print -u2 "Release gate failed: Sparkle must relaunch the outer semaCAD host bundle"
    exit 43
  fi
  if ! /usr/libexec/PlistBuddy \
      -c "Print :LSEnvironment:PYTHONDONTWRITEBYTECODE" "${TARGET_PLIST}" | \
      rg -qx '1'; then
    print -u2 "Release gate failed: semaCAD launch may modify signed bytecode resources"
    exit 39
  fi
done
for RUNTIME_ROOT in \
  "${APP}/Contents/Resources" \
  "${APP}/Contents/Helpers/SemaCADShadowWorker.app/Contents/lib" \
  "${APP}/Contents/Helpers/SemaCADShadowWorker.app/Contents/Mod" \
  "${APP}/Contents/Helpers/SemaCADShadowWorker.app/Contents/Ext" \
  "${APP}/Contents/Helpers/SemaCADShadowWorker.app/Contents/share"; do
  if [[ ! -d "${RUNTIME_ROOT}" ]] || \
     find "${RUNTIME_ROOT}" \( -type f -o -type d \) -perm -u+w -print -quit | grep -q .; then
    print -u2 "Release gate failed: semaCAD signed runtime resources are writable"
    exit 40
  fi
done
ENTITLEMENTS=$(codesign -d --entitlements :- "${APP}" 2>/dev/null)
if [[ "${ENTITLEMENTS}" == *"com.apple.security.get-task-allow"* ]]; then
  print -u2 "Release gate failed: get-task-allow is present"
  exit 10
fi
if [[ "${ENTITLEMENTS}" == *"com.apple.security.cs.disable-library-validation"* ]]; then
  print -u2 "Release gate failed: main app disables library validation"
  exit 12
fi
HELPER="${APP}/Contents/Helpers/SemaCADShadowWorker.app/Contents/MacOS/semacad-shadow-worker"
HELPER_PLIST="${APP}/Contents/Helpers/SemaCADShadowWorker.app/Contents/Info.plist"
if [[ ! -x "${HELPER}" ]]; then
  print -u2 "Release gate failed: Shadow Worker helper is missing"
  exit 13
fi
if ! /usr/libexec/PlistBuddy -c "Print :CFBundleIdentifier" "${HELPER_PLIST}" | \
      rg -qx 'com\.semacad\.desktop\.shadow-worker'; then
  print -u2 "Release gate failed: Shadow Worker bundle identifier is invalid"
  exit 26
fi
if [[ ! -f "${APP}/Contents/Resources/share/doc/FreeCAD/LICENSE.html" || \
      ! -f "${APP}/Contents/Resources/share/doc/semaCAD/SEMACAD-NOTICES.txt" || \
      ! -f "${APP}/Contents/Resources/share/doc/semaCAD/patches.manifest.json" ]]; then
  print -u2 "Release gate failed: required FreeCAD/semaCAD notices are missing"
  exit 16
fi
if [[ ! -f "${APP}/Contents/Resources/semacad.icns" || \
      ! -f "${APP}/Contents/Resources/share/semaCAD/branding/semacad-splash.png" ]]; then
  print -u2 "Release gate failed: semaCAD icon or splash asset is missing"
  exit 21
fi
if ! /usr/libexec/PlistBuddy -c "Print :CFBundleIconFile" \
      "${APP}/Contents/Info.plist" | rg -qx 'semacad\.icns'; then
  print -u2 "Release gate failed: bundle icon is not semacad.icns"
  exit 22
fi
if ! rg -q '<Application>semaCAD</Application>' \
      "${APP}/Contents/Resources/bin/branding.xml" || \
   ! rg -q '<SplashScreen>share/semaCAD/branding/semacad-splash.png</SplashScreen>' \
      "${APP}/Contents/Resources/bin/branding.xml"; then
  print -u2 "Release gate failed: semaCAD application or splash branding is missing"
  exit 23
fi
if rg -q 'semacad\.local' "${APP}/Contents/Resources/bin/branding.xml"; then
  print -u2 "Release gate failed: development branding URL is still configured"
  exit 17
fi
HELPER_ENTITLEMENTS=$(codesign -d --entitlements :- "${HELPER}" 2>/dev/null)
if [[ "${HELPER_ENTITLEMENTS}" != *"com.apple.security.app-sandbox"* ]]; then
  print -u2 "Release gate failed: Shadow Worker is not App Sandbox restricted"
  exit 14
fi
if [[ "${HELPER_ENTITLEMENTS}" == *"com.apple.security.network.client"* || \
      "${HELPER_ENTITLEMENTS}" == *"com.apple.security.network.server"* ]]; then
  print -u2 "Release gate failed: Shadow Worker has network entitlement"
  exit 15
fi
if ! file "${APP}/Contents/MacOS/FreeCAD" | rg -q 'arm64'; then
  print -u2 "Release gate failed: main executable is not arm64"
  exit 11
fi
SPARKLE="${APP}/Contents/Frameworks/Sparkle.framework"
UPDATER="${SPARKLE}/Versions/B/Updater.app"
AUTOUPDATE="${SPARKLE}/Versions/B/Autoupdate"
BRIDGE="${APP}/Contents/Frameworks/libSemaCADUpdater.dylib"
if [[ ! -d "${SPARKLE}" || ! -d "${UPDATER}" || ! -f "${AUTOUPDATE}" || ! -f "${BRIDGE}" ]]; then
  print -u2 "Release gate failed: Sparkle framework components are incomplete"
  exit 29
fi
if find "${SPARKLE}" -type d \( -name Installer.xpc -o -name Downloader.xpc \) \
    -print -quit | grep -q .; then
  print -u2 "Release gate failed: forbidden Sparkle XPC services are present"
  exit 30
fi
for TARGET in "${AUTOUPDATE}" "${UPDATER}" "${SPARKLE}" "${BRIDGE}"; do
  codesign --verify --strict --verbose=2 "${TARGET}"
done
if ! otool -L "${BRIDGE}" | rg -q '@rpath/Sparkle\.framework/Versions/B/Sparkle'; then
  print -u2 "Release gate failed: updater bridge does not use the embedded Sparkle framework"
  exit 31
fi
if ! file "${BRIDGE}" | rg -q 'arm64'; then
  print -u2 "Release gate failed: updater bridge is not arm64"
  exit 32
fi
EXPECTED_FEED=https://zdywrnm.github.io/SemaCAD/appcast-beta.xml
ACTUAL_FEED=$(/usr/libexec/PlistBuddy -c "Print :SUFeedURL" "${PLIST}")
if [[ "${ACTUAL_FEED}" != "${EXPECTED_FEED}" ]]; then
  print -u2 "Release gate failed: Sparkle beta feed URL is invalid"
  exit 33
fi
PUBLIC_ED_KEY=$(/usr/libexec/PlistBuddy -c "Print :SUPublicEDKey" "${PLIST}")
DEVELOPMENT_PLACEHOLDER='AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA='
PUBLIC_KEY_BYTES=$(print -rn -- "${PUBLIC_ED_KEY}" | base64 -D 2>/dev/null | wc -c | tr -d ' ')
if [[ "${PUBLIC_ED_KEY}" == "${DEVELOPMENT_PLACEHOLDER}" || "${PUBLIC_KEY_BYTES}" != "32" ]]; then
  print -u2 "Release gate failed: Sparkle public EdDSA key is invalid or a development placeholder"
  exit 37
fi
for SETTING in \
  'SUEnableAutomaticChecks:true' \
  'SUScheduledCheckInterval:86400' \
  'SUAutomaticallyUpdate:false' \
  'SUAllowsAutomaticUpdates:false' \
  'SUEnableSystemProfiling:false' \
  'SUEnableJavaScript:false' \
  'SUVerifyUpdateBeforeExtraction:true' \
  'SURequireSignedFeed:true' \
  'SURelaunchHostBundle:true' \
  'SUSignedFeedFailureExpirationInterval:0'; do
  KEY=${SETTING%%:*}
  VALUE=${SETTING#*:}
  if ! /usr/libexec/PlistBuddy -c "Print :${KEY}" "${PLIST}" | \
      tr '[:upper:]' '[:lower:]' | rg -qx "${VALUE}"; then
    print -u2 "Release gate failed: Sparkle setting ${KEY} is invalid"
    exit 34
  fi
done
if [[ -z "$(/usr/libexec/PlistBuddy -c 'Print :SUPublicEDKey' "${PLIST}")" ]]; then
  print -u2 "Release gate failed: Sparkle public EdDSA key is missing"
  exit 35
fi
if [[ "${MODE}" == "--pre-notarization" ]]; then
  print "RELEASE_SIGNATURE_GATE_OK"
else
  spctl --assess --type execute --verbose=4 "${APP}"
  print "RELEASE_BUNDLE_GATE_OK"
fi
