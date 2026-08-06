#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
SOURCE_APP=${1:?pristine FreeCAD.app is required}
DEVELOPMENT_IDENTITY=${2:?Apple Development identity is required}
RELEASE_IDENTITY=${3:?Developer ID Application identity is required}
VERSION=${4:?version is required}
BUILD_ID=${5:?build is required}
CHANNEL=${6:?channel is required}
MINIMUM_SYSTEM=${7:?minimum system is required}
SPARKLE_PUBLIC_ED_KEY=${8:?Sparkle public EdDSA key is required}
SPARKLE_KEY_ACCOUNT=${9:?Sparkle Keychain account is required}
NOTARY_PROFILE=${10:?notarytool Keychain profile is required}
RELEASE_TAG=${11:?immutable GitHub release tag is required}
RELEASE_COMMIT=${12:?release git commit is required}
RELEASE_NOTES=${13:?release notes file is required}
EVIDENCE_DIRECTORY=${14:?Beta evidence directory is required}
APPCAST_ARCHIVE_DIRECTORY=${15:?appcast archive directory is required}
PAGES_WORKTREE=${16:?clean gh-pages worktree is required}

if [[ "${VERSION}" != "0.2.0" || "${BUILD_ID}" != <-> || ${#BUILD_ID} -ne 10 || \
      "${CHANNEL}" != "beta" || "${MINIMUM_SYSTEM}" != "26.0" || \
      "${RELEASE_TAG}" != "v0.2.0-beta.1" ]]; then
  print -u2 "Release metadata does not match semaCAD 0.2.0 Beta 1"
  exit 2
fi
if [[ "$(git -C "${REPO_DIR}" rev-parse HEAD)" != "${RELEASE_COMMIT}" ]]; then
  print -u2 "Release commit does not match the current checkout"
  exit 3
fi
TAG_COMMIT=$(git -C "${REPO_DIR}" rev-parse "${RELEASE_TAG}^{commit}" 2>/dev/null || true)
if [[ "${TAG_COMMIT}" != "${RELEASE_COMMIT}" ]]; then
  print -u2 "Release tag is missing or does not point to the release commit"
  exit 13
fi
if [[ -n "$(git -C "${REPO_DIR}" status --porcelain)" ]]; then
  print -u2 "Release worktree must be clean"
  exit 4
fi
if [[ ! -f "${RELEASE_NOTES}" || ! -d "${APPCAST_ARCHIVE_DIRECTORY}" || \
      ( ! -d "${PAGES_WORKTREE}/.git" && ! -f "${PAGES_WORKTREE}/.git" ) ]]; then
  print -u2 "Release notes, appcast archive, or Pages worktree is missing"
  exit 5
fi
if [[ -n "$(git -C "${PAGES_WORKTREE}" status --porcelain)" ]]; then
  print -u2 "Pages worktree must be clean before release"
  exit 6
fi
if gh release view "${RELEASE_TAG}" --repo zdywrnm/SemaCAD >/dev/null 2>&1; then
  print -u2 "Immutable GitHub Release already exists: ${RELEASE_TAG}"
  exit 7
fi

ARTIFACT_DIRECTORY="${REPO_DIR}/artifacts/${RELEASE_TAG}"
DMG="${ARTIFACT_DIRECTORY}/semaCAD-${VERSION}-beta.1-macOS26-arm64.dmg"
HASH_FILE="${DMG}.sha256"
RESUME_PREPARED=0
if [[ -d "${ARTIFACT_DIRECTORY}" ]]; then
  if [[ ! -f "${DMG}" || ! -f "${HASH_FILE}" ]] || \
     find "${ARTIFACT_DIRECTORY}" -mindepth 1 -maxdepth 1 -type f \
       ! -name "${DMG:t}" ! -name "${HASH_FILE:t}" -print -quit | grep -q .; then
    print -u2 "Refusing ambiguous or incomplete release artifacts: ${ARTIFACT_DIRECTORY}"
    exit 8
  fi
  RESUME_PREPARED=1
elif [[ -e "${ARTIFACT_DIRECTORY}" ]]; then
  print -u2 "Release artifact path exists but is not a directory: ${ARTIFACT_DIRECTORY}"
  exit 8
fi

SPARKLE_FRAMEWORK=$("${REPO_DIR}/scripts/fetch_sparkle.sh")
SPARKLE_BIN="${SPARKLE_FRAMEWORK:h}/bin"
KEYCHAIN_PUBLIC_ED_KEY=$("${SPARKLE_BIN}/generate_keys" \
  --account "${SPARKLE_KEY_ACCOUNT}" -p)
if [[ "${KEYCHAIN_PUBLIC_ED_KEY}" != "${SPARKLE_PUBLIC_ED_KEY}" ]]; then
  print -u2 "Sparkle public key does not match the release Keychain account"
  exit 12
fi

PYTHONDONTWRITEBYTECODE=1 python3 "${REPO_DIR}/scripts/verify_beta_evidence.py" \
  "${EVIDENCE_DIRECTORY}" \
  --release-commit "${RELEASE_COMMIT}" \
  --build-id "${BUILD_ID}"

if (( RESUME_PREPARED == 0 )); then
  if [[ -e "${REPO_DIR}/dist/semaCAD.app" ]]; then
    print -u2 "Move aside the existing development bundle before preparing a release"
    exit 15
  fi
  "${REPO_DIR}/scripts/test.sh"
  "${REPO_DIR}/scripts/build_dev_app.sh" \
    "${SOURCE_APP}" \
    "${DEVELOPMENT_IDENTITY}" \
    "${VERSION}" \
    "${BUILD_ID}" \
    "${CHANNEL}" \
    "${MINIMUM_SYSTEM}" \
    "${SPARKLE_PUBLIC_ED_KEY}"

  APP="${REPO_DIR}/dist/semaCAD.app"
  "${REPO_DIR}/scripts/test_agent_runtime.sh"
  "${REPO_DIR}/scripts/test_freecad.sh" "${APP}"
  "${REPO_DIR}/scripts/test_workbench.sh" "${APP}"
  "${REPO_DIR}/scripts/test_workbench_widgets.sh" "${APP}"
  "${REPO_DIR}/scripts/test_all_workbenches.sh" "${APP}"
  "${REPO_DIR}/scripts/test_benchmarks.sh" "${APP}"
  "${REPO_DIR}/scripts/test_shadow_sandbox.sh" "${APP}"
  "${REPO_DIR}/scripts/test_gui_commit_flow.sh" "${APP}"
  "${REPO_DIR}/scripts/test_recovered_checkpoint_roundtrip.sh" "${APP}"
  "${REPO_DIR}/scripts/clean_test_bytecode.sh" "${APP}"

  "${REPO_DIR}/scripts/sign_release.sh" \
    "${APP}" \
    "${RELEASE_IDENTITY}" \
    "${VERSION}" \
    "${BUILD_ID}" \
    "${CHANNEL}" \
    "${MINIMUM_SYSTEM}" \
    "${SPARKLE_PUBLIC_ED_KEY}"

  mkdir -p "${ARTIFACT_DIRECTORY}"
  "${REPO_DIR}/scripts/create_dmg.sh" "${APP}" "${DMG}" "${RELEASE_IDENTITY}"
  "${REPO_DIR}/scripts/notarize_dmg.sh" "${DMG}" "${NOTARY_PROFILE}"
  HASH=$(shasum -a 256 "${DMG}" | awk '{print $1}')
  BYTES=$(stat -f %z "${DMG}")
  print "${HASH}  ${DMG:t}" >"${HASH_FILE}"
  chmod 400 "${HASH_FILE}"
else
  HASH=$(shasum -a 256 "${DMG}" | awk '{print $1}')
  BYTES=$(stat -f %z "${DMG}")
  if ! rg -qx "${HASH}  ${DMG:t}" "${HASH_FILE}"; then
    print -u2 "Prepared release SHA-256 file does not match the DMG"
    exit 16
  fi
fi

codesign --verify --verbose=2 "${DMG}"
xcrun stapler validate "${DMG}"
spctl --assess --type open --context context:primary-signature --verbose=4 "${DMG}"

if ! PYTHONDONTWRITEBYTECODE=1 python3 "${REPO_DIR}/scripts/verify_beta_evidence.py" \
  "${EVIDENCE_DIRECTORY}" \
  --release-commit "${RELEASE_COMMIT}" \
  --build-id "${BUILD_ID}" \
  --artifact-bytes "${BYTES}" \
  --artifact-sha256 "${HASH}"; then
  print -u2 "SEMACAD_BETA_RELEASE_PREPARED bytes=${BYTES} sha256=${HASH}"
  print -u2 "Complete final-package acceptance against this exact DMG, update evidence, then rerun."
  exit 14
fi

ARCHIVE_DMG="${APPCAST_ARCHIVE_DIRECTORY}/${DMG:t}"
if [[ -e "${ARCHIVE_DMG}" ]]; then
  print -u2 "Refusing to overwrite appcast archive asset: ${ARCHIVE_DMG}"
  exit 9
fi
cp "${DMG}" "${ARCHIVE_DMG}"
cp "${RELEASE_NOTES}" "${APPCAST_ARCHIVE_DIRECTORY}/${DMG:t:r}.md"
"${SPARKLE_BIN}/generate_appcast" \
  --account "${SPARKLE_KEY_ACCOUNT}" \
  --download-url-prefix "https://github.com/zdywrnm/SemaCAD/releases/download/${RELEASE_TAG}/" \
  --release-notes-url-prefix "https://zdywrnm.github.io/SemaCAD/" \
  --link "https://github.com/zdywrnm/SemaCAD/releases/tag/${RELEASE_TAG}" \
  --channel "${CHANNEL}" \
  --versions "${BUILD_ID}" \
  --maximum-versions 3 \
  --maximum-deltas 0 \
  -o "${APPCAST_ARCHIVE_DIRECTORY}/appcast-beta.xml" \
  "${APPCAST_ARCHIVE_DIRECTORY}"
APPCAST="${APPCAST_ARCHIVE_DIRECTORY}/appcast-beta.xml"
if ! rg -q 'sparkle:edSignature=' "${APPCAST}" || \
   ! rg -q '<!-- sparkle-signatures:' "${APPCAST}"; then
  print -u2 "Generated appcast is not signed"
  exit 10
fi
EXPECTED_ENCLOSURE_URL="https://github.com/zdywrnm/SemaCAD/releases/download/${RELEASE_TAG}/${DMG:t}"
ENCLOSURE_SIGNATURE=$(xmllint --xpath \
  "string((//*[local-name()='enclosure' and @url='${EXPECTED_ENCLOSURE_URL}'])[1]/@*[local-name()='edSignature'])" \
  "${APPCAST}")
ENCLOSURE_LENGTH=$(xmllint --xpath \
  "string((//*[local-name()='enclosure' and @url='${EXPECTED_ENCLOSURE_URL}'])[1]/@length)" \
  "${APPCAST}")
APPCAST_RELEASE_NOTES="${APPCAST_ARCHIVE_DIRECTORY}/${DMG:t:r}.md"
EXPECTED_RELEASE_NOTES_URL="https://zdywrnm.github.io/SemaCAD/${APPCAST_RELEASE_NOTES:t}"
RELEASE_NOTES_URL=$(xmllint --xpath \
  "string((//*[local-name()='releaseNotesLink'])[1])" "${APPCAST}")
RELEASE_NOTES_SIGNATURE=$(xmllint --xpath \
  "string((//*[local-name()='releaseNotesLink'])[1]/@*[local-name()='edSignature'])" \
  "${APPCAST}")
RELEASE_NOTES_LENGTH=$(xmllint --xpath \
  "string((//*[local-name()='releaseNotesLink'])[1]/@*[local-name()='length'])" \
  "${APPCAST}")
if [[ -z "${ENCLOSURE_SIGNATURE}" || "${ENCLOSURE_LENGTH}" != "${BYTES}" || \
      -z "${RELEASE_NOTES_SIGNATURE}" || \
      "${RELEASE_NOTES_URL}" != "${EXPECTED_RELEASE_NOTES_URL}" || \
      "${RELEASE_NOTES_LENGTH}" != "$(stat -f %z "${APPCAST_RELEASE_NOTES}")" ]]; then
  print -u2 "Generated appcast signatures, lengths, or release notes URL are invalid"
  exit 10
fi
"${SPARKLE_BIN}/sign_update" --account "${SPARKLE_KEY_ACCOUNT}" \
  --verify "${APPCAST}"
"${SPARKLE_BIN}/sign_update" --account "${SPARKLE_KEY_ACCOUNT}" \
  --verify "${ARCHIVE_DMG}" "${ENCLOSURE_SIGNATURE}"
"${SPARKLE_BIN}/sign_update" --account "${SPARKLE_KEY_ACCOUNT}" \
  --verify "${APPCAST_RELEASE_NOTES}" "${RELEASE_NOTES_SIGNATURE}"

gh release create "${RELEASE_TAG}" \
  --repo zdywrnm/SemaCAD \
  --verify-tag \
  --title "semaCAD ${VERSION} Beta 1" \
  --notes-file "${RELEASE_NOTES}" \
  "${DMG}" "${HASH_FILE}"

VERIFY_DIRECTORY=$(mktemp -d -t semacad-release-verify.XXXXXX)
trap 'find "${VERIFY_DIRECTORY}" -depth -delete' EXIT
gh release download "${RELEASE_TAG}" \
  --repo zdywrnm/SemaCAD \
  --pattern "${DMG:t}" \
  --dir "${VERIFY_DIRECTORY}"
REMOTE_DMG="${VERIFY_DIRECTORY}/${DMG:t}"
REMOTE_HASH=$(shasum -a 256 "${REMOTE_DMG}" | awk '{print $1}')
REMOTE_BYTES=$(stat -f %z "${REMOTE_DMG}")
if [[ "${REMOTE_HASH}" != "${HASH}" || "${REMOTE_BYTES}" != "${BYTES}" ]]; then
  print -u2 "Remote immutable asset size or hash does not match"
  exit 11
fi

PAGES_APPCAST="${PAGES_WORKTREE}/appcast-beta.xml"
PAGES_RELEASE_NOTES="${PAGES_WORKTREE}/${APPCAST_RELEASE_NOTES:t}"
cp "${APPCAST}" "${PAGES_APPCAST}"
cp "${APPCAST_RELEASE_NOTES}" "${PAGES_RELEASE_NOTES}"
git -C "${PAGES_WORKTREE}" add appcast-beta.xml "${PAGES_RELEASE_NOTES:t}"
git -C "${PAGES_WORKTREE}" commit -m "Publish ${RELEASE_TAG} beta appcast"
git -C "${PAGES_WORKTREE}" push origin HEAD:gh-pages

print "SEMACAD_BETA_RELEASE_PUBLISHED tag=${RELEASE_TAG} bytes=${BYTES} sha256=${HASH}"
