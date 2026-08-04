#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
REPO_DIR=${SCRIPT_DIR:h}
CACHE_ROOT=${1:-${REPO_DIR}/.deps}
VERSION=2.9.5
ARCHIVE_NAME="Sparkle-${VERSION}.tar.xz"
EXPECTED_BYTES=15557500
EXPECTED_SHA256=015336b601493e05c237964954bff6191370003d94edefe663724c88840d73cc
URL="https://github.com/sparkle-project/Sparkle/releases/download/${VERSION}/${ARCHIVE_NAME}"
ARCHIVE="${CACHE_ROOT}/${ARCHIVE_NAME}"
EXTRACTED="${CACHE_ROOT}/Sparkle-${VERSION}"

mkdir -p "${CACHE_ROOT}"
if [[ ! -f "${ARCHIVE}" ]]; then
  TEMP_ARCHIVE="${CACHE_ROOT}/.${ARCHIVE_NAME}.download"
  if [[ -e "${TEMP_ARCHIVE}" ]]; then
    print -u2 "Refusing to overwrite incomplete Sparkle download: ${TEMP_ARCHIVE}"
    exit 3
  fi
  curl --fail --location --silent --show-error "${URL}" --output "${TEMP_ARCHIVE}"
  mv "${TEMP_ARCHIVE}" "${ARCHIVE}"
fi

ACTUAL_BYTES=$(stat -f %z "${ARCHIVE}")
ACTUAL_SHA256=$(shasum -a 256 "${ARCHIVE}" | awk '{print $1}')
if [[ "${ACTUAL_BYTES}" != "${EXPECTED_BYTES}" ]]; then
  print -u2 "Sparkle archive size mismatch: ${ACTUAL_BYTES}"
  exit 4
fi
if [[ "${ACTUAL_SHA256}" != "${EXPECTED_SHA256}" ]]; then
  print -u2 "Sparkle archive SHA-256 mismatch: ${ACTUAL_SHA256}"
  exit 5
fi

TEMP_DIRECTORY=$(mktemp -d "${CACHE_ROOT}/.Sparkle-${VERSION}.extract.XXXXXX")
trap 'rm -rf "${TEMP_DIRECTORY}"' EXIT
tar -xJf "${ARCHIVE}" -C "${TEMP_DIRECTORY}"
FRESH_FRAMEWORK="${TEMP_DIRECTORY}/Sparkle.framework"
if [[ ! -d "${FRESH_FRAMEWORK}" ]]; then
  print -u2 "Sparkle.framework is missing from the verified archive"
  exit 7
fi

# Never trust a prior extracted cache tree. The pinned archive is re-extracted
# on every invocation, so any framework-tree tampering is replaced rather than
# silently embedded into a signed application.
if [[ -L "${EXTRACTED}" ]]; then
  print -u2 "Refusing symlinked Sparkle extraction cache: ${EXTRACTED}"
  exit 8
fi
rm -rf "${EXTRACTED}"
mv "${TEMP_DIRECTORY}" "${EXTRACTED}"
trap - EXIT

FRAMEWORK="${EXTRACTED}/Sparkle.framework"
print "${FRAMEWORK}"
