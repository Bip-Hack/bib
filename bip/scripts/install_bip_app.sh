#!/usr/bin/env bash
set -euo pipefail

# Idempotent Spotlight-ready installer for /Applications/Bip.app.
#
# Builds Release `BipNative` + Release `BipOverlay`, stages the bundle in /tmp
# with complete Info.plist (CFBundleIdentifier=dev.plovhack.bip, LSUIElement=true,
# BipProjectRoot, all 6 TCC usage descriptions), signs with stable `BipDevSign`,
# verifies strictly, and ONLY THEN swaps /Applications/Bip.app so an existing
# TCC-granted bundle is NEVER clobbered if signing fails (e.g., over SSH).

export PATH="/opt/homebrew/bin:${HOME}/.local/bin:${PATH}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIP_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
# Hardened-runtime resource exceptions (mic, camera, Apple Events, Photos, Calendars); without them tccd denies silently.
ENTITLEMENTS="${SCRIPT_DIR}/bip_app.entitlements"
[[ -f "${ENTITLEMENTS}" ]] || { echo "ERROR: ${ENTITLEMENTS} missing" >&2; exit 1; }
SWIFT_DIR="${BIP_ROOT}/swift"
OVERLAY_DIR="${BIP_ROOT}/overlay"

APP_DEST="/Applications/Bip.app"
CERT_NAME="BipDevSign"
BUILD_CONFIG="release"
ALLOW_ADHOC=0
SKIP_OVERLAY=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dest)
      APP_DEST="$2"
      shift 2
      ;;
    --cert)
      CERT_NAME="$2"
      shift 2
      ;;
    --debug)
      BUILD_CONFIG="debug"
      shift
      ;;
    --skip-overlay)
      SKIP_OVERLAY=1
      shift
      ;;
    --allow-adhoc)
      ALLOW_ADHOC=1
      shift
      ;;
    -h|--help)
      cat <<'USAGE'
Usage: install_bip_app.sh [--dest /Applications/Bip.app] [--cert BipDevSign] [--debug] [--skip-overlay] [--allow-adhoc]

Builds BipNative + BipOverlay (release), stages /Applications/Bip.app with Spotlight
launch support + all 6 TCC usage keys, signs with BipDevSign, and atomically installs.
If codesign fails (for example over SSH when login keychain blocks non-GUI signing),
leaves any existing signed /Applications/Bip.app untouched.
USAGE
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
done

echo "[1/5] Building BipNative (${BUILD_CONFIG})..."
(cd "${SWIFT_DIR}" && swift build -c "${BUILD_CONFIG}" --product BipNative)
BIN_PATH="$(cd "${SWIFT_DIR}" && swift build -c "${BUILD_CONFIG}" --show-bin-path)/BipNative"
if [[ ! -x "${BIN_PATH}" ]]; then
  echo "ERROR: Built BipNative binary not found at ${BIN_PATH}" >&2
  exit 1
fi

if [[ "${SKIP_OVERLAY}" -eq 0 ]]; then
  echo "[2/5] Building BipOverlay (${BUILD_CONFIG})..."
  (cd "${OVERLAY_DIR}" && swift build -c "${BUILD_CONFIG}" --product BipOverlay)
else
  echo "[2/5] Skipping BipOverlay build (--skip-overlay)"
fi

STAGING_DIR="$(mktemp -d "${TMPDIR:-/tmp}/bip_app_staging.XXXXXX")"
cleanup_staging() {
  rm -rf "${STAGING_DIR}"
}
trap cleanup_staging EXIT

STAGED_APP="${STAGING_DIR}/Bip.app"
CONTENTS_DIR="${STAGED_APP}/Contents"
MACOS_DIR="${CONTENTS_DIR}/MacOS"
RESOURCES_DIR="${CONTENTS_DIR}/Resources"

echo "[3/5] Staging Spotlight bundle at ${STAGED_APP} (BipProjectRoot=${BIP_ROOT})..."
mkdir -p "${MACOS_DIR}" "${RESOURCES_DIR}"
cp "${BIN_PATH}" "${MACOS_DIR}/BipNative"
chmod 0755 "${MACOS_DIR}/BipNative"
# Built from one SVG source by assets/brand/build_brand.py at the repository root.
cp "${BIP_ROOT}/../assets/brand/AppIcon.icns" "${RESOURCES_DIR}/AppIcon.icns"

cat > "${CONTENTS_DIR}/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key>
    <string>en</string>
    <key>CFBundleDisplayName</key>
    <string>Bip</string>
    <key>CFBundleExecutable</key>
    <string>BipNative</string>
    <key>CFBundleIconFile</key>
    <string>AppIcon</string>
    <key>CFBundleIdentifier</key>
    <string>dev.plovhack.bip</string>
    <key>CFBundleInfoDictionaryVersion</key>
    <string>6.0</string>
    <key>CFBundleName</key>
    <string>Bip</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>1.0.0</string>
    <key>CFBundleVersion</key>
    <string>2</string>
    <key>BipProjectRoot</key>
    <string>${BIP_ROOT}</string>
    <key>LSMinimumSystemVersion</key>
    <string>15.0</string>
    <key>LSUIElement</key>
    <true/>
    <key>NSHighResolutionCapable</key>
    <true/>
    <key>NSMicrophoneUsageDescription</key>
    <string>Bip listens locally while Push-to-Talk or wake word is active to run your macOS voice commands offline.</string>
    <key>NSSpeechRecognitionUsageDescription</key>
    <string>Bip transcribes spoken commands locally on Apple Silicon to control macOS apps and settings.</string>
    <key>NSRemindersFullAccessUsageDescription</key>
    <string>Bip creates reminders in Apple Reminders when you ask by voice.</string>
    <key>NSRemindersUsageDescription</key>
    <string>Bip creates reminders in Apple Reminders when you ask by voice.</string>
    <key>NSCalendarsFullAccessUsageDescription</key>
    <string>Bip creates events in Apple Calendar when you ask by voice.</string>
    <key>NSCalendarsUsageDescription</key>
    <string>Bip creates events in Apple Calendar when you ask by voice.</string>
    <key>NSAppleEventsUsageDescription</key>
    <string>Bip uses macOS Automation to toggle Dark Mode and create notes in Apple Notes when requested.</string>
    <key>NSScreenCaptureUsageDescription</key>
    <string>Bip captures a single target window only on explicitly approved visual escalation turns.</string>
</dict>
</plist>
PLIST

echo "[4/5] Code-signing staged bundle with '${CERT_NAME}'..."
SIGN_OK=0
if security find-identity -v -p codesigning 2>/dev/null | grep -Fq "\"${CERT_NAME}\""; then
  if codesign --force --deep --options runtime --entitlements "${ENTITLEMENTS}" --timestamp=none \
      --sign "${CERT_NAME}" "${STAGED_APP}" 2>&1 \
    && codesign --verify --deep --strict --verbose=1 "${STAGED_APP}" 2>&1; then
    SIGN_OK=1
  else
    echo "WARNING: codesign with '${CERT_NAME}' failed (expected over non-GUI SSH when login keychain rejects signing)." >&2
    echo "Existing ${APP_DEST} was NOT modified." >&2
    echo "Run locally on the MacBook Pro:" >&2
    echo "  ${BIP_ROOT}/scripts/install_bip_app.sh" >&2
    exit 1
  fi
elif [[ "${ALLOW_ADHOC}" -eq 1 ]]; then
  codesign --force --deep --entitlements "${ENTITLEMENTS}" --sign - "${STAGED_APP}"
  codesign --verify --deep --strict "${STAGED_APP}"
  SIGN_OK=1
else
  echo "ERROR: Stable certificate '${CERT_NAME}' not found. Existing ${APP_DEST} was NOT modified." >&2
  exit 1
fi

# Never install a bundle whose signature lost the mic entitlement: push-to-talk would hear silence (G37).
if [[ "${SIGN_OK}" -eq 1 ]] && ! codesign -d --entitlements - --xml "${STAGED_APP}" 2>/dev/null \
    | grep -q "com.apple.security.device.audio-input"; then
  echo "ERROR: signed bundle has no com.apple.security.device.audio-input entitlement; ${APP_DEST} NOT modified." >&2
  exit 1
fi

if [[ "${SIGN_OK}" -eq 1 ]]; then
  echo "[5/5] Installing signed bundle to ${APP_DEST}..."
  BACKUP_APP=""
  if [[ -d "${APP_DEST}" ]]; then
    BACKUP_APP="${STAGING_DIR}/Bip.app.prev"
    mv "${APP_DEST}" "${BACKUP_APP}"
  fi
  if mv "${STAGED_APP}" "${APP_DEST}"; then
    rm -rf "${BACKUP_APP}"
    LSREG="/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"
    if [[ -x "${LSREG}" ]]; then
      "${LSREG}" -f "${APP_DEST}" >/dev/null 2>&1 || true
    fi
    echo "SUCCESS: Spotlight-ready ${APP_DEST} installed & verified (Cmd+Space -> Bip -> Enter)."
  else
    if [[ -n "${BACKUP_APP}" && -d "${BACKUP_APP}" ]]; then
      mv "${BACKUP_APP}" "${APP_DEST}" || true
    fi
    echo "ERROR: Failed to move staged app to ${APP_DEST}; previous bundle restored." >&2
    exit 1
  fi
fi
